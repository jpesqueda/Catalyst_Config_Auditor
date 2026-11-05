# Contributing

## Setup (Windows / PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python Catalyst_Config_Auditor.py --help
python -m unittest discover -s tests -v
```

## Before opening a PR
1. Preserve the single-file application (`Catalyst_Config_Auditor.py`) and public CLI flags unless a change is intentional.
2. Add offline fixture-based tests for new parser or rendering behavior; do not require switch access in CI.
3. Keep comments/docstrings in English and use fictitious hostnames, serials, MACs and RFC 5737 documentation IPv4 addresses.
4. Prefer parsing that verifies its record count/columns; keep the original output and use RAW on unrecognized formats.
5. Keep `PROJECT_CONTEXT.md`, `CHANGELOG.md` and the version constant in sync.
6. Never add production outputs or credentials. Generated variable YAML can contain BGP secrets.

## New parsing templates
For NTC/TextFSM, add `Custom_Parsers/NTC/cisco_ios_show_*.textfsm`, update `Custom_Parsers/NTC/index`, and add a synthetic sample test. For TTP, add an appropriately named `.ttp` in `Custom_Parsers/TTP/`. Verify on sanitized device outputs because IOS-XE may use multiple formatting variants.
