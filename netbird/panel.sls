{#- Objects of the NetBird panel through its REST API. See docs/internals/SPEC.md section 6. -#}
{%- from 'netbird/map.jinja' import require with context -%}
{{- require('netbird:server:dir') -}}
{{- require('netbird:panel:url') -}}
{{- require('netbird:panel:token') -}}

{%- set dir = salt['pillar.get']('netbird:server:dir') ~ '/panel' -%}
{%- set script = dir ~ '/netbird_apply.py' -%}
{%- set token = dir ~ '/token' -%}

{%- set desired = {'schema_version': 1} -%}
{%- for key, value in salt['pillar.get']('netbird:panel').items() if key not in ('token', 'url') -%}
  {%- do desired.update({key: value}) -%}
{%- endfor -%}
{%- set desired_json = desired | json(sort_keys=True, indent=2) -%}

{%- set python = 'python3 ' ~ script | quote -%}
{%- set options = ' --desired - --token-file ' ~ token | quote
                  ~ ' --url ' ~ salt['pillar.get']('netbird:panel:url') | quote -%}
{#- A plain string: the json filter returns markup, and joining that with ~ escapes quotes. -#}
{%- set not_installed = '{"changed": true, "comment": '
                        ~ '"netbird_apply.py will be installed, then the panel is compared"}' -%}

netbird_panel_dir:
  file.directory:
    - name: {{ dir | json }}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0700'

netbird_panel_token:
  file.managed:
    - name: {{ token | json }}
    - contents_pillar: netbird:panel:token
    - show_changes: False
    - user: root
    - group: root
    - mode: '0600'
    - require:
      - file: netbird_panel_dir

netbird_panel_script:
  file.managed:
    - name: {{ script | json }}
    - source: salt://netbird/files/netbird_apply.py
    - user: root
    - group: root
    - mode: '0700'
    - require:
      - file: netbird_panel_dir

# For the diff in the state output and for runs by hand; the command below gets the same on stdin.
netbird_panel_desired:
  file.managed:
    - name: {{ (dir ~ '/desired.json') | json }}
    - contents: {{ desired_json | json }}
    - user: root
    - group: root
    - mode: '0600'
    - require:
      - file: netbird_panel_dir

# With test=true Salt runs test_name, which only reads. On the first run there is no script yet.
netbird_panel_apply:
  cmd.run:
    - name: {{ (python ~ ' apply' ~ options) | json }}
    - stdin: {{ desired_json | json }}
    - stateful:
      - test_name: {{ ('if [ -f ' ~ script | quote ~ ' ] && [ -f ' ~ token | quote ~ ' ]; then '
                       ~ python ~ ' plan' ~ options ~ '; else echo ' ~ not_installed | quote
                       ~ '; fi') | json }}
    - require:
      - file: netbird_panel_token
      - file: netbird_panel_script
      - file: netbird_panel_desired
