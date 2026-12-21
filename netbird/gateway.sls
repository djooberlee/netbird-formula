{#- The NetBird client as a routing peer. docs/internals/SPEC.md section 8. -#}
{%- from 'netbird/map.jinja' import require with context -%}
{%- for key in ('management_url', 'version', 'setup_key') -%}
{{- require('netbird:gateway:' ~ key) -}}
{%- endfor -%}
{%- set gateway = salt['pillar.get']('netbird:gateway') -%}
{%- if gateway['version'] | string == 'latest' -%}
{{- raise('netbird-formula: netbird:gateway:version needs a fixed version, not latest') -}}
{%- endif -%}

{%- set dir = '/usr/local/lib/netbird-formula' -%}
{%- set script = dir ~ '/netbird_gateway.py' -%}
{%- set key_file = dir ~ '/setup_key' -%}
{%- set options = ' --management-url ' ~ gateway['management_url'] | quote
                  ~ ' --wireguard-port ' ~ gateway.get('wireguard_port', 51820)
                  ~ (' --disable-dns' if gateway.get('disable_dns', True) else '')
                  ~ (' --disable-client-routes' if gateway.get('disable_client_routes', True) else '')
                  ~ (' --dns-resolver-address ' ~ gateway['dns_resolver_address'] | quote
                     if 'dns_resolver_address' in gateway else '')
                  ~ ' --setup-key-file ' ~ key_file -%}
{#- A plain string: the json filter returns markup, and joining that with ~ escapes quotes. -#}
{%- set not_installed = '{"changed": true, "comment": '
                        ~ '"the client will be installed, then registered if it is not yet"}' %}

netbird_gateway_apt_key:
  file.managed:
    - name: /usr/share/keyrings/netbird-archive-keyring.gpg
    - source: salt://netbird/files/netbird-archive-keyring.gpg
    - user: root
    - group: root
    - mode: '0644'

netbird_gateway_apt_source:
  file.managed:
    - name: /etc/apt/sources.list.d/netbird.list
    - contents: deb [signed-by=/usr/share/keyrings/netbird-archive-keyring.gpg] https://pkgs.netbird.io/debian stable main
    - user: root
    - group: root
    - mode: '0644'
    - require:
      - file: netbird_gateway_apt_key

netbird_gateway_package:
  pkg.installed:
    - name: netbird
    - version: {{ gateway['version'] | string | json }}
    - hold: True
    - update_holds: True
    - require:
      - file: netbird_gateway_apt_source

netbird_gateway_service:
  service.running:
    - name: netbird
    - enable: True
    - require:
      - pkg: netbird_gateway_package

netbird_gateway_ipv4_forwarding:
  sysctl.present:
    - name: net.ipv4.ip_forward
    - value: 1
{% if gateway.get('ipv6_forwarding', False) %}
netbird_gateway_ipv6_forwarding:
  sysctl.present:
    - name: net.ipv6.conf.all.forwarding
    - value: 1
{% endif %}
netbird_gateway_script:
  file.managed:
    - name: {{ script }}
    - source: salt://netbird/files/netbird_gateway.py
    - makedirs: True
    - user: root
    - group: root
    - mode: '0700'

# On the host only while a registration is needed; the script deletes it afterwards. Keep it directly
# before the script: if a state between them failed, the key would stay.
netbird_gateway_setup_key:
  file.managed:
    - name: {{ key_file }}
    - contents_pillar: netbird:gateway:setup_key
    - show_changes: False
    - user: root
    - group: root
    - mode: '0600'
    - unless: {{ ('python3 ' ~ script ~ ' registered' ~ options) | json }}
    - require:
      - service: netbird_gateway_service
      - file: netbird_gateway_script
      - sysctl: netbird_gateway_ipv4_forwarding
      {%- if gateway.get('ipv6_forwarding', False) %}
      - sysctl: netbird_gateway_ipv6_forwarding
      {%- endif %}

netbird_gateway_client:
  cmd.run:
    - name: {{ ('python3 ' ~ script ~ ' apply' ~ options) | json }}
    - stateful:
      - test_name: {{ ('if [ -f ' ~ script ~ ' ]; then python3 ' ~ script ~ ' plan' ~ options
                       ~ '; else echo ' ~ not_installed | quote ~ '; fi') | json }}
    - require:
      - file: netbird_gateway_setup_key
