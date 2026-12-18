"""Render .sls files and pillar.example without Salt: plain Jinja plus stand-ins for its filters."""
import json
import pathlib
import shlex

import jinja2
import markupsafe
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


class RaisedInTemplate(Exception):
    pass


def _raise(message):
    raise RaisedInTemplate(message)


def _environment():
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(ROOT)),
                             extensions=["jinja2.ext.do"], keep_trailing_newline=True)
    # Markup, as in Salt: joining such a value with ~ escapes the quotes of the other part.
    env.filters["json"] = lambda value, sort_keys=True, indent=None: markupsafe.Markup(json.dumps(
        value, sort_keys=sort_keys, indent=indent, ensure_ascii=False))
    env.filters["quote"] = shlex.quote
    env.globals["raise"] = _raise
    return env


def template(source, **context):
    return _environment().from_string(source).render(**context)


def pillar_example():
    return yaml.safe_load((ROOT / "pillar.example").read_text() and
                          _environment().get_template("pillar.example").render())


def _with_pillar(template, pillar):
    def pillar_get(key, default=None):
        value = pillar
        for part in key.split(":"):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    return _environment().get_template(template).render(salt={"pillar.get": pillar_get})


def sls_text(name, pillar):
    return _with_pillar("netbird/%s.sls" % name, pillar)


def managed_file(name, pillar):
    """A template that file.managed renders on the host."""
    return _with_pillar("netbird/files/" + name, pillar)


def sls(name, pillar):
    """{state id: (function, {argument: value})}"""
    out = {}
    for state_id, body in (yaml.safe_load(sls_text(name, pillar)) or {}).items():
        (function, arguments), = body.items()
        out[state_id] = (function, {k: v for item in arguments for k, v in item.items()})
    return out
