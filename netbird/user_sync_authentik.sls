{#- A timer that blocks NetBird users who lost access in Authentik. docs/internals/SPEC.md section 7. -#}
{%- from 'netbird/map.jinja' import require with context -%}
{%- set enabled = salt['pillar.get']('netbird:user_sync_authentik:enabled', True) -%}
{{- require('netbird:server:dir') -}}
{%- if not enabled %}

netbird_user_sync_authentik_stopped:
  service.dead:
    - name: netbird-user-sync-authentik.timer
    - enable: False

{%- else -%}
{%- for key in ('netbird_url', 'netbird_token', 'authentik_url', 'authentik_token', 'allowed_groups') -%}
{{- require('netbird:user_sync_authentik:' ~ key) -}}
{%- endfor -%}
{%- set dir = salt['pillar.get']('netbird:server:dir') ~ '/user_sync_authentik' %}

netbird_user_sync_authentik_dir:
  file.directory:
    - name: {{ dir | json }}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0700'

netbird_user_sync_authentik_script:
  file.managed:
    - name: {{ (dir ~ '/netbird_user_sync_authentik.py') | json }}
    - source: salt://netbird/files/netbird_user_sync_authentik.py
    - user: root
    - group: root
    - mode: '0700'
    - require:
      - file: netbird_user_sync_authentik_dir

# Holds the tokens. A template, so that they are not in the rendered state.
netbird_user_sync_authentik_env:
  file.managed:
    - name: {{ (dir ~ '/env') | json }}
    - source: salt://netbird/files/netbird-user-sync-authentik.env.jinja
    - template: jinja
    - show_changes: False
    - user: root
    - group: root
    - mode: '0600'
    - require:
      - file: netbird_user_sync_authentik_dir
{% for unit in ('service', 'timer') %}
netbird_user_sync_authentik_{{ unit }}:
  file.managed:
    - name: /etc/systemd/system/netbird-user-sync-authentik.{{ unit }}
    - source: salt://netbird/files/netbird-user-sync-authentik.{{ unit }}.jinja
    - template: jinja
    - user: root
    - group: root
    - mode: '0644'
    - require:
      - file: netbird_user_sync_authentik_script
      - file: netbird_user_sync_authentik_env
{% endfor %}
netbird_user_sync_authentik_reload:
  cmd.run:
    - name: systemctl daemon-reload
    - onchanges:
      - file: netbird_user_sync_authentik_service
      - file: netbird_user_sync_authentik_timer

netbird_user_sync_authentik_running:
  service.running:
    - name: netbird-user-sync-authentik.timer
    - enable: True
    - require:
      - cmd: netbird_user_sync_authentik_reload
    - watch:
      - file: netbird_user_sync_authentik_timer
{%- endif %}

# What the former state `netbird.user_sync` left. Only after the new timer is in place.
netbird_user_sync_authentik_old_timer:
  service.dead:
    - name: netbird-user-sync.timer
    - enable: False
    - require:
      - service: netbird_user_sync_authentik_{{ 'running' if enabled else 'stopped' }}

netbird_user_sync_authentik_old_files:
  file.absent:
    - names:
      - /etc/systemd/system/netbird-user-sync.timer
      - /etc/systemd/system/netbird-user-sync.service
      - {{ (salt['pillar.get']('netbird:server:dir') ~ '/user_sync') | json }}
    - require:
      - service: netbird_user_sync_authentik_old_timer

netbird_user_sync_authentik_old_reload:
  cmd.run:
    - name: systemctl daemon-reload
    - onchanges:
      - file: netbird_user_sync_authentik_old_files
