{#- The panel: Docker Compose with Traefik, dashboard and the combined server. docs/SPEC.md section 5. -#}
{%- from 'netbird/map.jinja' import require with context -%}
{%- for key in ('dir', 'domain', 'letsencrypt_email', 'secrets:auth_secret',
                'secrets:session_cookie_encryption_key', 'secrets:store_encryption_key') -%}
{{- require('netbird:server:' ~ key) -}}
{%- endfor -%}
{%- for image in ('server', 'dashboard', 'traefik') -%}
  {%- set path = 'netbird:server:images:' ~ image -%}
  {{- require(path) -}}
  {%- set name = (salt['pillar.get'](path) | string).split('/')[-1] -%}
  {%- set tag = name.split(':')[1] if ':' in name else '' -%}
  {%- if tag in ('', 'latest') -%}
    {{- raise('netbird-formula: ' ~ path ~ ' needs a fixed version, not latest or an empty one') -}}
  {%- endif -%}
{%- endfor -%}
{%- set dir = salt['pillar.get']('netbird:server:dir') -%}
{%- set all_running = 'test "$(docker compose ps --services --status running | sort | xargs)" = "dashboard netbird-server traefik"' %}

netbird_server_docker:
  test.fail_without_changes:
    - name: docker compose is not installed on this host, install Docker with the Compose plugin first
    - unless: docker compose version
    - failhard: True

netbird_server_dir:
  file.directory:
    - name: {{ dir | json }}
    - makedirs: True
    - require:
      - test: netbird_server_docker
{% for state, file, mode in (('compose', 'docker-compose.yml', '0644'),
                             ('dashboard', 'dashboard.env', '0644'),
                             ('config_file', 'config.yaml', '0600')) %}
netbird_server_{{ state }}:
  file.managed:
    - name: {{ (dir ~ '/' ~ file) | json }}
    - source: salt://netbird/files/{{ file }}.jinja
    - template: jinja
    - user: root
    - group: root
    - mode: '{{ mode }}'
    {%- if file == 'config.yaml' %}
    - show_changes: False
    {%- endif %}
    - require:
      - file: netbird_server_dir
{% endfor %}
# Interrupts the clients for some seconds, so only after a real change.
netbird_server_up:
  cmd.run:
    - name: docker compose up -d
    - cwd: {{ dir | json }}
    - require:
      - file: netbird_server_config_file
    - onchanges:
      - file: netbird_server_compose
      - file: netbird_server_dashboard

# Compose does not see a change inside a mounted file.
netbird_server_config:
  cmd.run:
    - name: docker compose up -d --force-recreate --no-deps netbird-server
    - cwd: {{ dir | json }}
    - require:
      - cmd: netbird_server_up
    - onchanges:
      - file: netbird_server_config_file

# For a container that was stopped although no file changed.
netbird_server_running:
  cmd.run:
    - name: docker compose up -d
    - cwd: {{ dir | json }}
    - unless: {{ ('cd ' ~ dir | quote ~ ' && ' ~ all_running) | json }}
    - require:
      - cmd: netbird_server_config

netbird_server_answers:
  http.wait_for_successful_query:
    - name: https://{{ salt['pillar.get']('netbird:server:domain') }}/api/instance
    - status: 200
    - wait_for: 180
    - request_interval: 3
    - onchanges:
      - cmd: netbird_server_up
      - cmd: netbird_server_config
      - cmd: netbird_server_running
