# Catalyst Config Auditor v1.3.9

Windows-compatible single Python script; Cisco IOS-XE/ Catalyst 9k. No Genie/pyATS or Linux required. The script only collects and renders; it never writes configuration to devices.

## Installation

```powershell
py -m pip install -r requirements.txt
```

Libraries: Netmiko, PyYAML, Jinja2, optional TTP and ntc-templates/TextFSM for Excel. Without optional parsers, built-in Python parsing and one-column RAW still work.

## What's new in v1.3.9

1. **Excel:** One `Summary` worksheet plus one worksheet per `show` command. `Parsing_Summary` removed. The parser engine/status/count and fallback details are logged per command in `output/Logs_<hostname>/`.
2. **RAW fallback:** one column `RAW`, one original text line per row. No `Line` and `Raw output` pair. Source text is still fully retained in `Commands_Output.txt`.
3. **Custom NTC:** `--ntc-dir Custom_Parsers/NTC` allows a `TextFSM/index` directory or direct `cisco_ios_show_<command>.textfsm` filename. It can also use the installed built-in NTC collection when custom templates don't match. No global environment changes are required.
4. **New backup filename:** `output/<hostname>/Backups/<hostname>_running_Config.txt`. Offline `--vars` continues to support legacy `Running_Config.txt`.
5. **Routed interfaces:** moved from `var_main.yaml` to `var_interfaces.yaml` under `routed_interfaces`. Includes routed physical and routed Port-channel interfaces. The original L3 interface blocks are included in `template_interfaces.j2`; IP/description values can be edited in the YAML. Do not auto-convert trunks/routed links to access.
6. **Serial_Number:** `--vars` reads `show inventory` and `show version` from the saved `Commands_Output.txt`, prioritizing chassis serials rather than PSU/module serials. Falls back to `license udi pid ... sn ...` if available in the running config. Otherwise `Serial_Number: null` and the log explains the missing data.
7. **Compact interface Jinja2:** uses whitespace-control tags, preserving required Cisco indentation with no blank lines for absent options. Access-port policy is an editable *generic baseline*, not a production-ready as-is reconstruction.

## Examples

```powershell
# Online collection: hostname_running_Config.txt, commands and Excel
python Catalyst_Config_Auditor.py -ho SW01 --collect --cmd-file cmd.txt

# Offline parse using TTP, custom NTC, installed NTC, existing Python parsers then RAW
python Catalyst_Config_Auditor.py -ho SW01 --excel --parser auto --overwrite

# Explicit custom NTC folder
python Catalyst_Config_Auditor.py -ho SW01 --excel --parser auto --ntc-dir Custom_Parsers/NTC --overwrite

# Use only NTC templates; unmatched command output becomes RAW
python Catalyst_Config_Auditor.py -ho SW01 --excel --parser ntc --overwrite

# Inspect parser availability and templates
python Catalyst_Config_Auditor.py --parser-check

# Try specific saved CLI output, no network connection
python Catalyst_Config_Auditor.py --parser-test "show interfaces trunk" --input examples/show_interfaces_trunk.txt --parser auto

# Offline extraction from existing backups
python Catalyst_Config_Auditor.py -ho SW01 --vars --overwrite

# Offline extraction from a file with no inventory: serial may be unavailable
python Catalyst_Config_Auditor.py --vars --from-config examples/LAB-SW01_running_Config.txt

# Render configuration (NO network write)
python Catalyst_Config_Auditor.py --create --template output/SW01/Variables/template_main.j2 --variables output/SW01/Variables/var_main.yaml --overwrite
```

## Parser selection

- `auto`: proven built-in Python parsers first for `show version`, inventory, interface status/description/counters/trunk/IP brief; otherwise TTP -> custom NTC -> installed NTC -> existing Python parser -> RAW.
- `ttp`: TTP only -> RAW.
- `ntc`: external custom NTC, then installed NTC -> RAW.
- `custom`: Python parsers -> RAW.
- `raw`: raw data only.

The NTC templates here are examples migrated from the earlier Custom Parsers v1.0 bundle. Test them against your platform's **real outputs**. TextFSM may parse a subset of multi-section commands; the built-in Python parsers are preferred automatically where they better preserve whole tables. A `PARSED` status signals recognized data, not guaranteed exhaustive capture.

## File layout

```
output/
  SW01/
    Backups/
      SW01_running_Config.txt
      Commands_Output.txt
      SW01_Commands.xlsx
    Variables/
      var_main.yaml
      var_interfaces.yaml
      template_main.j2
      template_interfaces.j2
  Logs_SW01/
    SW01_COLLECT_<timestamp>.log
    SW01_EXCEL_<timestamp>.log
    SW01_VARS_<timestamp>.log
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

The tests use only illustrative RFC 5737 IPs and synthetic SNs; no switch connection. The package has not been validated with a real Netmiko SSH connection nor with the installed TextFSM/TTP parsing engines in this build environment. Test saved CLI outputs on your Windows machine first.

## Security

Do not commit collected configurations, real command outputs, generated BGP passwords or logs to public GitHub repositories. `--overwrite` replaces previously edited YAML/Jinja2 files. Review generated config before any device wipe, restart or deployment.


## Uploading this package to GitHub

1. Extract the ZIP; use the **`Catalyst_Config_Auditor`** folder as the repository root.
2. In **GitHub Desktop**, choose **File → Add local repository** and select that folder. If it is not already a Git repository, follow the prompt to create one there; alternatively create a new repository with this folder as its local path.
3. Check the **Changes** view and confirm that no device outputs, passwords, backups or real inventories are staged.
4. Commit with a message such as `Release v1.3.9`, then choose **Publish repository**. Prefer **Private** until the code and contents are reviewed.
5. On GitHub, check that the **Actions** workflow runs the offline tests; if Actions is disabled, tests can be run locally using the command above.

Additional documentation: [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md), [`CHANGELOG.md`](CHANGELOG.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md).

**Licensing:** No open-source license has been selected. Add an appropriate `LICENSE` file deliberately before distributing the code publicly.
