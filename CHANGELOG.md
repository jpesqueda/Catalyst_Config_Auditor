# CHANGELOG

## v1.5.1 — 2026-12-16

- New interactive numbered menu for no-argument invocation, with repeat-until-exit.
- New AIO: one read-only SSH session/device; running-config backup, show commands, Excel and YAML variables.
- Preserve advanced CLI arguments but hide them in regular `--help`.
- Interactive file/folder selection for `--excel` and `--create-full`.
- `--create-full` preserves editable AIO YAML files and generates only missing Jinja2.
- Explicit `--logs` and `--overwrite` behavior; regression tests for AIO and interactive mode.


## v1.5.0 — 2026-12-16

- Five independent modes: `--collect`, `--backup-only`, `--excel`, `--create`, `--create-full`.
- Include defaulted unconfigured physical ports using `show interfaces status` or `--interfaces-file`.
- Configurable interface defaults in `variables_selection.yaml`: description, access VLAN, voice VLAN and mode.
- Remove obsolete `arp_limit_rate`; preserve optional `arp_trust`.
- New configuration filename `hostname_NEW_CONFIG.txt`; preserve trunk/routed roles.
- Log creation is opt-in through `--logs`.
- Package installable via PyPI with `catalyst-auditor` console command.

## [1.3.9] — 2026-11-04
- Parse recognized `show` outputs into Excel columns; use a single `RAW` column for unmatched commands.
- Remove the `Parsing_Summary` worksheet and write per-command parser results to logs.
- Support external custom NTC/TextFSM templates using `--ntc-dir`; keep TTP, built-in Python parsers and RAW fallback.
- Save configuration backups as `<hostname>_running_Config.txt` (legacy naming remains readable for offline extraction).
- Include routed interfaces in `var_interfaces.yaml` and their reusable blocks in generated interface templates.
- Try saved `show inventory`, `show version`, and `license udi` for chassis serial identification.
- Reduce extra lines in generated interface Jinja2 while preserving Cisco indentation.

## [1.3.8]
- Remove Genie/pyATS integration and runtime dependency; retain TTP/custom/RAW parsing.

## [1.3.7]
- Independently preserve existing `ip arp inspection trust` and `ip arp inspection limit rate N` commands; do not inject defaults.

## [1.3.6]
- Introduce optional TTP parsing, offline parser test/check and engine reporting.

## [1.3.5]
- Simplify VLAN/BGP/secondary-IP variable structures and generic Jinja2 templates.
