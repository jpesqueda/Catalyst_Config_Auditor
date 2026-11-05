# Changelog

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
