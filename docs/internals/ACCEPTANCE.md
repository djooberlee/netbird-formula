# Acceptance criteria and test plan

Three kinds of checks: verification of assumptions (before coding), automatic tests (written
before the code they test), checks on a test instance.

## 1. Verification of assumptions

Do these first. Write the answer next to each item and correct SPEC and DESIGN when reality
differs. Items marked (host) need a read-only command on a server.

| # | Question | How | Answer |
|---|---|---|---|
| V-1 | Does `cmd.run` `stateful` with `test_name` behave as DESIGN §2.4 says in the Salt of the image? | Read `salt/states/cmd.py` inside the image built by `./.docker_build.sh` (version 3006). | **No, DESIGN was wrong.** Salt 3006.31: the whole stdout must be one JSON object; text before a JSON line fails the state (tried with the parser of the image). `test_name`, `None` in test mode and failure on a non-zero exit code work as described. REQ-P-2 and DESIGN §2.4 corrected: the list of changes goes to stderr. |
| V-2 | Is `GET /api/instance` reachable without a token? | `curl -s -o /dev/null -w '%{http_code}' https://<domain>/api/instance` | Yes. 200 without a token, body `{"setup_required":false}`; the source registers the path as a bypass of authentication. |
| V-3 | Does the 0.85 client have `netbird up --setup-key-file` and `netbird status --json`? | (host) `netbird up --help`, `netbird status --help` on the gateway | Yes, both (client 0.85.1 in a container, no host needed). But `netbird up` on a connected client ignores new flags and exits with 0; only `down` and `up` change a setting, the identity and the address stay. Without access to the URL in its configuration the client stays in `Connecting` and `up` may never return. REQ-W-3, 5, 8, 9 written from this. |
| V-4 | Limits for names of groups, networks, resources, policies: length, characters, uniqueness; what a duplicate returns. | OpenAPI file first; then the panel source (`management/server` in netbirdio/netbird at tag v0.85.1); last, against a test panel with a throwaway network. | From the source. Networks, resources: no limit of length or characters, even empty is accepted; groups, policies: only not empty. Unique: resource names per **account** (duplicate: 422), API groups (409). Not unique: networks, policies, groups from an identity provider. Own rule set in REQ-P-41; REQ-P-18, 24, 26 changed. Not tried on a panel. |
| V-5 | Does `DELETE /networks/{id}` remove its resources and routers? | Source, then test panel as in V-4. | Yes, in one transaction: resources, then routers, then the network (source). Deleting a resource that a reverse proxy service uses is refused. |
| V-6 | Does `PUT /accounts/{id}` need the whole `settings` object? Does a partial one reset the rest? | Source (`shared/management/http/api`, handler of accounts). Never try on the panel with a partial object. | Yes, the whole object. Missing keys are reset to zero values; a missing `extra` is kept, a partial `extra` is reset inside (source). REQ-P-35, 36 added. |
| V-7 | Can a token learn its own expiry (REQ-P-28)? | `GET /users` (field `is_current`), then `GET /users/{id}/tokens`. | Yes, with a limit: `GET /users` marks the current user, `GET /users/{id}/tokens` gives `expiration_date` and `last_used`, but not which token is in use. `GET /users/current` is refused for service users. REQ-P-28 kept. |
| V-8 | Which `netbirdio/dashboard` tag matches server 0.85.1? | Docker Hub tags, dashboard releases on GitHub, the `getting-started.sh` of that release. | No official mapping. `v2.101.0` (2026-12-07) is the first with the settings of 0.85; `v2.102.1` (2026-12-14) is the last before server 0.85.2 and is the one to pin. `v2.103.0` adds an exit node page backed by the management API, not checked against 0.85.1. |
| V-9 | Maximum page size or pagination of `GET` list endpoints with more than 1000 objects. | About 1100 resources were seen returned in one response; confirm in source. | No pagination in any `/api` list endpoint we use (source). |
| V-10 | How do clients behave with several hundred domain resources? | Experiment on a test panel: 50, 200, 700 domains; Windows and a phone; connect time, memory, whether sites open. | |

## 2. Automatic tests

Naming: the test function name or docstring contains the requirement id, for example
`test_req_p_22_refuses_mass_delete`. One requirement may need several tests.

### 2.1 `netbird_apply.py` (highest priority)

Validation (REQ-P-24, 25, 33):

- rejects: wrong schema version, missing keys, wrong types, duplicate names, unknown group in
  a resource, router, or policy, invalid address (`300.1.1.1`, `10.0.0.0/33`, `exa mple.com`,
  empty), a CIDR with host bits, a prefix shorter than `limits:min_prefix` and `0.0.0.0/0` (REQ-P-29), an upper-case domain, duplicate address in one network (also
  `192.0.2.1` and `192.0.2.1/32`), the same resource name in two networks, a name that is
  empty, too long or has a space at the end, `latest`-style nonsense in booleans;
- rejects in policies (REQ-P-34): no rule, two rules, `ports` together with `port_ranges`,
  ports with protocol `all` or `icmp`; in routers: both or neither of `peer`, `peer_groups`;
- rejects in settings (REQ-P-36): unknown, read-only and group id keys;
- accepts: host IP, CIDR, domain, `*.domain`, group `All`, groups from `external_groups`;
- reports all errors at once, not only the first;
- a resource equal to a keep-out address is skipped; a CIDR that contains a keep-out address
  is skipped; both are named in the output; neighbours are not affected.

Planning, pure functions (REQ-P-4, 10..18, 26, 30..32, 34, 35):

- empty panel plus desired state gives creates in the right order;
- equal states give an empty plan;
- each compared field of each type, changed alone, gives exactly one update;
- a field we do not own, changed in the panel, gives no update;
- list order differences give no update;
- managed object missing from desired gives a delete; unmanaged one does not;
- same name, unmanaged: error; with `adopt: true`: update that adds the marker;
- `absent` deletes managed and unmanaged; absent name that does not exist is fine;
- groups: never deleted without `absent`; `jwt` and `integration` groups untouchable; `All`
  untouchable;
- router by missing peer name: skipped with a warning, rest applied;
- an extra router in a managed network is deleted, in an unmanaged network it is not;
- two networks, policies or groups with one name in the panel: error when the name is used;
- a host address that the panel returns with `/32` gives no update;
- a resource that moves to another network: delete directly before create;
- an update of a group keeps its resources, of a policy its posture checks and rule id, of the
  settings every key we do not own (the fake resets what is missing, as the panel does);
- an existing policy with two rules: error;
- `adopt: true` without `rules`: the rule stays; without an existing policy: error;
- a managed network that left the pillar with an unmanaged resource in it: error; through
  `absent`: deleted;
- a resource name held by a network listed in `absent`: deleted there, then created;
- a router with a missing peer protects the other routers of its network from deletion;
- deletions are ordered exit nodes, name servers, policies, resources, routers, networks, groups.

Guards (REQ-P-20..23, 27):

- more deletes than `max_delete`, and more than `max_delete_percent`: refused, exit 1, zero
  non-GET requests; with `allow_mass_delete` it proceeds; objects deleted together with their
  network are counted;
- the percentage is ignored for a type with `percent_min_objects` managed objects or fewer and
  checked with one more; `max_delete` applies in both cases;
- zero desired networks with managed networks present: refused;
- panel returns 500, 401, HTML, a JSON list where an object is expected, a timeout: exit 1,
  zero non-GET requests;
- failure on the third change of five: two done, three not attempted, comment lists what was
  done, exit 1; a following run finishes the rest.

Contract (REQ-P-1..7, 28):

- `plan` sends only GET (assert on the fake's request log);
- second `apply` sends only GET and prints `"changed": false`;
- the whole stdout is one JSON object with the required keys in every exit path, including
  errors; the list of changes is on stderr; warnings and refusals are also in `comment`;
- long lists are cut to 10 names plus a count;
- the token never appears in stdout or stderr, also when the server echoes headers in an
  error and when an exception is raised;
- token file missing, empty, unreadable: exit 1;
- token expiring within the limit: warning in the comment.

Scale: 1200 resources desired, equal panel: plan in under 5 seconds on the fake; adding one
resource sends exactly one POST.

### 2.2 `netbird_user_sync_authentik.py` (REQ-U-1..8)

Cases:
active and allowed (kept), deactivated, not in an allowed group, not found, two accounts with
one email of which one is active, owner, local user, service user, user without email, limit
exceeded, Authentik down, Authentik returns an empty list, paging of Authentik, dry run
changes nothing, second run after apply does nothing, nobody in an allowed group, an answer
without groups, a user that cannot be blocked, missing settings, tokens not in the output.

### 2.3 `netbird_gateway.py` (REQ-W-2, 3, 5, 6)

With a fake `default.json` and a fake `netbird` command on `PATH`: not registered gives
"register"; registered with equal settings gives nothing; one setting differs gives "change";
another management URL gives an error (never re-register silently); the key is not printed;
`plan` runs no changing command; `up` that claims success but changed nothing is a failure; `up`
that fails after `down` is tried again and reported; a client that does not answer is an error.

### 2.4 `.sls` rendering

For each state with the example pillar: renders without error; contains the expected state
ids; no secret appears in a `name` or `cmd`; `latest` image is rejected (REQ-S-1); missing
secret is an error (REQ-S-5); `desired.json` rendered twice is byte-identical (REQ-P-42);
the Compose template rendered with the test instance values equals the snapshot except for
the expected lines (REQ-G-8).

## 3. Checks on a test instance

One step at a time, `test=true` before every apply. Order matters.

| # | Check | Pass when |
|---|---|---|
| A-1 | `state.apply netbird.user_sync_authentik test=true`, then apply, on the panel host | timer active; a journal line every minute; a deactivated test user is blocked within two minutes |
| A-2 | `state.apply netbird.server test=true` on the panel host | diff shows only what SPEC §5.4 allows |
| A-3 | `state.apply netbird.server` | containers up, same volumes, dashboard opens, existing peers connected, login through Authentik works |
| A-4 | `state.apply netbird.server` again | zero changes |
| A-5 | `state.apply netbird.gateway test=true`, then apply, on the gateway | no re-registration, peer keeps its NetBird IP, other services of the host untouched |
| A-6 | install the files as in DESIGN §2.4, then `state.apply netbird.panel test=true` with a small pillar (one network, twelve resources: A-11 needs more than `percent_min_objects` after A-10) | plan lists exactly these creates |
| A-7 | apply A-6, then again | objects exist with the marker; second run zero changes |
| A-8 | change one resource by hand in the dashboard, run again | it is put back; nothing else changes |
| A-9 | create an unmanaged object by hand, run again | it is left alone |
| A-10 | remove one resource from pillar, run | exactly one delete |
| A-11 | empty the resource list in pillar, run | refused by the mass-delete guard, nothing deleted |
| A-12 | full route list from pillar (about 1100 resources) | all created; desktop and phone clients get them; second run zero changes; run time recorded |
| A-13 | `Default` policy disabled through pillar | from a client: gateway ports closed, resources still reachable |
| A-14 | add a server to `ip/*` pillar, run the daily command | one resource appears |
| A-15 | wrong API token in pillar | state fails, nothing changed, the token is not in the output |
| A-16 | `state.apply netbird.user_sync_authentik` on a host with the old `netbird.user_sync`, then again | exactly one timer, `netbird-user-sync-authentik.timer`, is left and runs; the directory `user_sync` is gone; second run zero changes |

## 4. Definition of done for the first version

All REQ have tests and the tests pass under Python 3.8 and the local Python; V-1 to V-9
answered; A-1 to A-15 passed on a test instance; README and `pillar.example` written.

## 5. Requirement to test mapping

Fill in while writing tests: one line per requirement, `REQ-id: test names`. A requirement
with an empty line is not done.

- REQ-G-1: `test_req_p_6_and_g_1_second_run`
- REQ-G-2: the plan and test-run tests of each state (`test_req_p_7_*`, `test_req_w_6_*`, `test_req_u_10_*`); on an instance A-1, A-2, A-5, A-6
- REQ-G-3: `test_req_g_3_values_come_from_pillar`
- REQ-G-4: `test_req_g_4_modes`, `test_req_g_4_token_is_not_in_the_rendered_state`, `test_req_s_5_and_g_4_secrets_are_hidden`
- REQ-G-5: the whole suite runs on Python 3.8 without further packages for the scripts
- REQ-G-6: `test_states` of each state
- REQ-G-7: no custom modules in the repository; on an instance A-1 to A-6
- REQ-G-8: `test_req_g_8_files_equal_the_installer`, `test_req_g_8_compose_file_differs_only_where_allowed`
- REQ-G-9: review
- REQ-G-10: `test_docs.py`, all `test_req_g_10_*`
- REQ-S-1: `test_req_s_1_image_without_a_version`, `test_req_s_1_other_fixed_images`
- REQ-S-2: `test_req_s_2_project_name_does_not_depend_on_the_directory`
- REQ-S-3: `test_req_s_3_when_compose_runs`
- REQ-S-4: `test_req_s_4_waits_only_after_a_start`, `test_req_s_4_wait_command_succeeds_after_some_errors`, `test_req_s_4_wait_command_gives_up`
- REQ-S-5: `test_req_s_5_missing_secret`, `test_req_s_5_and_g_4_secrets_are_hidden`
- REQ-S-6: `test_req_s_6_nothing_is_removed`
- REQ-S-7: `test_req_s_7_docker_is_checked_first`
- REQ-P-1: `test_req_p_1_plan_only_reads`
- REQ-P-2: `test_req_p_2_one_json_object_with_all_keys`, `test_req_p_2_list_is_on_stderr_and_cut`, `test_req_p_2_wrong_arguments`
- REQ-P-3: `test_req_p_3_first_change_fails`, `test_req_p_3_exception_is_not_a_traceback`
- REQ-P-4: `test_req_p_4_desired_state_from_stdin`, `test_req_p_4_plan_equals_apply`, `test_req_p_4_one_field_gives_one_update`, `test_req_p_4_both_commands_get_the_same_desired_state`
- REQ-P-5: `test_req_p_5_redirect_does_not_take_the_token_along`, `test_req_p_5_token_is_never_printed`, `test_req_p_5_token_cut_by_the_length_limit`, `test_req_p_5_bad_token_file`, `test_req_p_5_unreadable_token_file`
- REQ-P-6: `test_req_p_6_and_g_1_second_run`
- REQ-P-7: `test_req_p_7_first_test_run`, `test_req_p_7_commands_run_in_a_shell`
- REQ-P-8: `test_req_p_8_missing_key`
- REQ-P-10: `test_req_p_10_marker`, `test_req_p_10_marker_counts_only_at_the_end`
- REQ-P-11: `test_req_p_11_managed_is_deleted_unmanaged_is_not`
- REQ-P-12: `test_req_p_12_unmanaged_twin`, `test_req_p_12_resource_in_another_network`
- REQ-P-13: `test_req_p_13_absent`, `test_req_p_13_desired_and_absent`
- REQ-P-14: `test_req_p_14_group_peers`, `test_req_p_14_groups_are_not_deleted`, `test_req_p_14_groups_of_identity_provider`, `test_req_p_14_group_is_both_managed_and_external`
- REQ-P-15: `test_req_p_15_and_16_other_types_untouched`
- REQ-P-16: `test_req_p_15_and_16_other_types_untouched`, `test_req_p_16_group_all`
- REQ-P-17: `test_req_p_17_router_not_in_pillar`
- REQ-P-18: `test_req_p_18_ambiguous_name`, `test_req_p_18_ambiguous_peer_and_absent`
- REQ-P-19: `test_req_p_19_unmanaged_resource_in_a_removed_network`
- REQ-P-20: `test_req_p_20_network_without_resources`, `test_req_p_20_null_for_a_network_with_resources`, `test_req_p_20_null_elsewhere`, `test_req_p_20_strange_answer`, `test_req_p_20_strange_account`, `test_req_p_20_timeout`, `test_req_p_20_nobody_listens`
- REQ-P-21: `test_req_p_21_failed_read_changes_nothing`
- REQ-P-22: `test_req_p_22_absolute_limit`, `test_req_p_22_at_the_limit_is_allowed`, `test_req_p_22_percent`, `test_req_p_22_two_of_eleven_is_allowed`, `test_req_p_22_exactly_at_the_percentage_is_allowed`, `test_req_p_22_percent_is_ignored_for_ten_objects`, `test_req_p_22_percent_min_objects_from_pillar`, `test_req_p_22_one_policy_of_three`, `test_req_p_22_absolute_limit_for_few_objects`, `test_req_p_22_types_are_counted_separately`, `test_req_p_22_network_counts_with_its_content`, `test_req_p_22_absent_network_counts_with_its_content`, `test_req_p_22_rejects_percent_min_objects`
- REQ-P-23: `test_req_p_23_zero_networks`, `test_req_p_23_empty_panel_is_fine`
- REQ-P-24: `test_req_p_24_external_group_must_exist`, `test_req_p_24_accepts_base`, `test_req_p_24_defaults`, `test_req_p_24_accepts_address`, `test_req_p_24_rejects_address`, `test_req_p_24_accepts_group_all_and_external`, `test_req_p_24_rejects_schema_version`, `test_req_p_24_rejects_non_object`, `test_req_p_24_rejects_missing_section`, `test_req_p_24_rejects_bad_section`, `test_req_p_24_unknown_keys_everywhere`, `test_req_p_24_rejects_missing_resource_key`, `test_req_p_24_rejects_non_boolean`, `test_req_p_24_unknown_group`, `test_req_p_24_reports_all_errors_at_once`, `test_req_p_24_resource_names_unique_in_panel`, `test_req_p_24_rejects_router`, `test_req_p_24_rejects_duplicate_router`, `test_req_p_24_invalid_never_reaches_the_panel`
- REQ-P-50 (`test_apply_exit_nodes.py`, also ownership and order for this type): `test_req_p_50_defaults`, `test_req_p_50_rejects`, `test_req_p_50_rejects_missing_key`, `test_req_p_50_name_has_at_most_40_characters`, `test_req_p_50_creates`, `test_req_p_50_each_field_gives_one_update`, `test_req_p_50_nobody_is_switched_without_asking`, `test_req_p_50_unregistered_peer`
- REQ-P-52: `test_req_p_52_warning`
- REQ-P-55: `test_req_p_55_gateway_of_a_network`, `test_req_p_55_group_filled_by_the_same_run`
- REQ-P-56: `test_req_p_56_not_in_pillar_is_an_error`
- REQ-P-57: `test_req_p_57_endpoint_is_gone`
- REQ-P-53 (`test_apply_nameservers.py`, also ownership, order and guards for this type): `test_req_p_53_accepts_and_defaults`, `test_req_p_53_rejects`, `test_req_p_53_rejects_missing_key`, `test_req_p_53_name_has_at_most_40_characters`, `test_req_p_53_desired_and_absent`, `test_req_p_53_creates_with_the_addresses_of_the_peers`, `test_req_p_53_plan_writes_nothing`, `test_req_p_53_only_certain_domains`, `test_req_p_53_each_field_gives_one_update`, `test_req_p_53_new_address_of_a_gateway_is_followed`, `test_req_p_53_unregistered_peer_skips_the_entry`, `test_req_p_53_renamed_peer_leaves_the_entry_as_it_is`, `test_req_p_53_requests_only_name_servers_below_dns`
- REQ-P-54: `test_req_p_54_one_server_for_every_name`, `test_req_p_54_no_warning`, `test_req_p_54_two_names_for_one_address`
- REQ-P-29: `test_req_p_29_rejects_short_prefix`, `test_req_p_29_accepts_default_prefix`, `test_req_p_29_min_prefix_can_be_changed`, `test_req_p_29_zero_is_an_error_with_any_limit`, `test_req_p_29_rejects_bad_min_prefix`, `test_req_p_29_default`, `test_req_p_29_without_keep_out_never_reaches_the_panel`
- REQ-P-25: `test_req_p_25_keep_out`, `test_req_p_25_long_list_is_cut`
- REQ-P-26: `test_req_p_26_creates_in_order`, `test_req_p_26_created_content`, `test_req_p_26_resource_moves_to_another_network`, `test_req_p_26_name_held_by_an_absent_network`, `test_req_p_26_deletes_in_reverse_order`
- REQ-P-27: `test_req_p_27_stops_in_the_middle`, `test_req_p_27_created_without_id`
- REQ-P-28: `test_req_p_28_warns`, `test_req_p_28_silent_when_far`, `test_req_p_28_takes_the_token_used_last`, `test_req_p_28_unknown_expiry_does_not_stop`
- REQ-P-30: `test_req_p_30_order_does_not_matter`
- REQ-P-31: `test_req_p_31_names_are_case_sensitive`
- REQ-P-32: `test_req_p_32_missing_peer`, `test_req_p_32_renamed_peer_keeps_its_router`
- REQ-P-33: `test_req_p_33_host_with_prefix_is_equal`, `test_req_p_33_duplicate_address`, `test_req_p_33_same_address_in_two_networks_is_fine`
- REQ-P-34: `test_req_p_34_existing_policy_with_two_rules`, `test_req_p_34_adopt_without_rules`, `test_req_p_34_rejects_rule`, `test_req_p_34_rejects_missing_rule_key`, `test_req_p_34_exactly_one_rule`
- REQ-P-35: `test_req_p_35_foreign_fields_give_no_update`, `test_req_p_35_group_keeps_resources_and_peers`, `test_req_p_35_policy_keeps_checks_and_rule_id`, `test_req_p_35_rule_with_a_resource_as_destination`, `test_req_p_35_settings_keep_the_rest`
- REQ-P-36: `test_req_p_36_rejects_settings`, `test_req_p_36_accepts_settings`
- REQ-P-40: `test_req_p_40_map_to_resources`, `test_req_p_40_names_that_share_an_address`, `test_req_p_40_order_of_the_map_does_not_matter`
- REQ-P-41: `test_req_p_41_rejects_names`, `test_req_p_41_rejects_names_of_other_types`, `test_req_p_41_accepts_255_characters`, `test_req_p_41_macro_trims_names`
- REQ-P-42: `test_req_p_42_rendering_is_stable`
- REQ-U-1: `test_req_u_1_who_is_blocked`, `test_req_u_1_email_case_and_spaces`, `test_req_u_1_request_keeps_role_and_groups`
- REQ-U-2: `test_req_u_2_skipped_users`
- REQ-U-3: `test_req_u_3_never_unblocks`
- REQ-U-4: `test_req_u_4_strange_authentik`, `test_req_u_4_second_page_fails`, `test_req_u_4_no_active_users`, `test_req_u_4_active_flag_must_be_a_boolean`, `test_req_u_4_nobody_in_an_allowed_group`, `test_req_u_4_authentik_is_away`, `test_req_u_4_strange_netbird`
- REQ-U-5: `test_req_u_5_limit`
- REQ-U-6: `test_req_u_6_dry_run`, `test_req_u_6_wrong_argument_is_an_error`
- REQ-U-7: `test_req_u_7_two_accounts_with_one_email`
- REQ-U-8: `test_req_u_8_echoed_tokens_are_hidden`, `test_req_u_8_redirect_is_not_followed`, `test_req_u_8_files_with_tokens`, `test_req_u_8_strange_values_survive`
- REQ-U-9: `test_req_u_9_units`, `test_req_u_9_timer_runs_and_restarts_on_change`
- REQ-U-10: `test_req_u_10_nothing_starts_the_service_itself`
- REQ-U-11: `test_req_u_11_one_failure_does_not_protect_the_others`
- REQ-U-12: `test_req_u_12_disabled`
- REQ-U-13: `test_req_u_13_missing_setting`, `test_req_u_13_bad_setting`, `test_req_u_13_missing_key`
- REQ-U-14: `test_req_u_14_no_other_state_needs_authentik`
- REQ-U-15: `test_req_u_15_the_state_removes_what_the_old_one_left`; on an instance A-16
- REQ-W-1: `test_req_w_1_repository_and_package`, `test_req_w_1_version_is_fixed`
- REQ-W-2: `test_req_w_2_register`, `test_req_w_2_key_is_removed_after_a_failure`, `test_req_w_2_registration_without_a_key`, `test_req_w_2_setup_key`, `test_req_w_2_nothing_can_fail_between_the_key_and_the_script`
- REQ-W-3: `test_req_w_3_nothing_to_do`, `test_req_w_3_one_setting_differs`, `test_req_w_3_stopped_client_is_connected_again`, `test_req_w_3_options`
- REQ-W-10: `test_req_w_10_resolver_address`, `test_req_w_10_without_the_key_it_is_left_alone`, `test_req_w_10_not_applied_is_a_failure`, `test_req_w_10_rejects`, `test_req_w_10_resolver_address_is_optional`
- REQ-W-4: `test_req_w_4_forwarding`
- REQ-W-5: `test_req_w_5_up_fails_once_after_down`, `test_req_w_5_up_keeps_failing_after_down`, `test_req_w_5_down_fails`, `test_req_w_5_slow_down_goes_on_with_up`, `test_req_w_5_lost_ssh_does_not_stop_the_script`, `test_req_w_5_never_deregisters`, `test_req_w_5_no_dangerous_command`
- REQ-W-6: `test_req_w_6_plan_when_the_client_is_not_installed`, `test_req_w_6_first_test_run`
- REQ-W-7: `test_req_w_7_service`
- REQ-W-8: `test_req_w_8_another_panel`, `test_req_w_8_registered_in_the_cloud`, `test_req_w_8_other_scheme_or_port_is_another_panel`
- REQ-W-9: `test_req_w_9_up_that_changes_nothing_is_a_failure`, `test_req_w_9_not_connected_after_up`, `test_req_w_9_identity_changed`, `test_req_w_9_hanging_up`, `test_req_w_9_client_gives_no_clear_state`
