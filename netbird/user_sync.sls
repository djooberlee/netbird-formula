{#- A timer that blocks NetBird users who lost access in Authentik. docs/SPEC.md section 7. -#}
{%- from 'netbird/map.jinja' import require with context -%}
{%- if not salt['pillar.get']('netbird:user_sync:enabled', True) %}

netbird_user_sync_stopped:
  service.dead:
    - name: netbird-user-sync.timer
    - enable: False

{%- else -%}
{{- require('netbird:server:dir') -}}
{%- for key in ('netbird_url', 'netbird_token', 'authentik_url', 'authentik_token', 'allowed_groups') -%}
{{- require('netbird:user_sync:' ~ key) -}}
{%- endfor -%}
{%- set dir = salt['pillar.get']('netbird:server:dir') ~ '/user_sync' %}

netbird_user_sync_dir:
  file.directory:
    - name: {{ dir | json }}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0700'

netbird_user_sync_script:
  file.managed:
    - name: {{ (dir ~ '/netbird_user_sync.py') | json }}
    - source: salt://netbird/files/netbird_user_sync.py
    - user: root
    - group: root
    - mode: '0700'
    - require:
      - file: netbird_user_sync_dir

# Holds the tokens. A template, so that they are not in the rendered state.
netbird_user_sync_env:
  file.managed:
    - name: {{ (dir ~ '/env') | json }}
    - source: salt://netbird/files/netbird-user-sync.env.jinja
    - template: jinja
    - show_changes: False
    - user: root
    - group: root
    - mode: '0600'
    - require:
      - file: netbird_user_sync_dir
{% for unit in ('service', 'timer') %}
netbird_user_sync_{{ unit }}:
  file.managed:
    - name: /etc/systemd/system/netbird-user-sync.{{ unit }}
    - source: salt://netbird/files/netbird-user-sync.{{ unit }}.jinja
    - template: jinja
    - user: root
    - group: root
    - mode: '0644'
    - require:
      - file: netbird_user_sync_script
      - file: netbird_user_sync_env
{% endfor %}
netbird_user_sync_reload:
  cmd.run:
    - name: systemctl daemon-reload
    - onchanges:
      - file: netbird_user_sync_service
      - file: netbird_user_sync_timer

netbird_user_sync_running:
  service.running:
    - name: netbird-user-sync.timer
    - enable: True
    - require:
      - cmd: netbird_user_sync_reload
    - watch:
      - file: netbird_user_sync_timer
{%- endif %}
