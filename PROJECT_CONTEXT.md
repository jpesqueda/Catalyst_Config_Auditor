# PROJECT_CONTEXT — Catalyst Config Auditor

## Project
`Catalyst_Config_Auditor.py` audits Cisco IOS-XE Catalyst 9000 devices, collects read-only CLI outputs and configuration backups, builds an Excel workbook with one sheet per show command, extracts editable YAML variables and Jinja2 templates, and renders configurations **offline**. It does **not** deploy configurations or erase devices.

## Current version
**1.3.9** (2026-11-04). Keep this file and `CHANGELOG.md` updated when releasing a new version.

## Supported environment
Windows 10/11; Python 3.10+; `netmiko`, `PyYAML`, `Jinja2`, optional TTP and NTC/TextFSM from `requirements.txt`. **Genie and pyATS are not required and must not be reintroduced without an explicit design decision.**

## Features
- Online: `--collect` or `--backup`; `-AIO` collects, exports Excel and extracts variables.
- Offline: `--excel` reprocesses saved outputs; `--vars` extracts YAML/Jinja2; `--create` renders arbitrary Jinja2+YAML.
- Parsing: `--parser {auto,ttp,ntc,custom,raw}` and `--ntc-dir`, `--parser-dir`, `--parser-test`, `--parser-check`.
- Excel: `Summary` plus a sheet per CLI command. No `Parsing_Summary` sheet; parsing outcomes go to dated logs. Fallback is **one** `RAW` column, no `Line` column.
- `--vars`: serial from saved `show inventory` / `show version` / `license udi`; routed physical interfaces and routed port-channels in `var_interfaces.yaml`; independent DAI `arp_trust` and `arp_limit_rate` fields only when commands are configured.
- Jinja2 interfaces: compact whitespace-safe output, without converting routed/trunk ports to access by default.

## CLI arguments
See `python Catalyst_Config_Auditor.py --help`; notably `-ho`, `-hf`, `-u`, `-p`, `-o`, `--collect`, `--vars`, `--excel`, `--create`, `-AIO`, `--parser`, `--ntc-dir`, `--parser-dir`, `--selection`, `--overwrite`.

## Repository files
- `Catalyst_Config_Auditor.py`: the only application Python script.
- `variables_selection.yaml`: extraction feature switches.
- `cmd.txt`: sample read-only show commands.
- `Custom_Parsers/NTC/`: textfsm templates and index.
- `Custom_Parsers/TTP/`: TTP templates.
- `tests/`: offline regression tests.
- `examples/`: fabricated outputs for documentation/test only.
- `.github/workflows/`: CI for syntax and offline tests.

## Generated files (NOT to commit)
`output/<host>/Backups/<host>_running_Config.txt`, `Commands_Output.txt`, `<host>_Commands.xlsx`; `output/<host>/Variables/{var_main.yaml,var_interfaces.yaml,template_main.j2,template_interfaces.j2}`; and `output/Logs_<host>/*`.

## Validation and known limitations
Run `python -m unittest discover -s tests -v`. Tests cover synthetic offline data; validate TTP/NTC parsing on actual **sanitized** IOS-XE outputs before trusting row completeness. Serial may be null when inventory/version are absent. Review generated Jinja2 carefully before use on devices; this project never pushes configuration.

## Security rules
Do not commit real running-configs, command outputs, logs, generated YAML (may contain BGP passwords), credentials, IP inventory or SSH secrets. Synthetic RFC 5737 example addresses are acceptable. `.gitignore` provides basic protection, not a guarantee if files are manually uploaded.
