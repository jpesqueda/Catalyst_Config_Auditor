# NTC / TextFSM directory

Put your `cisco_ios_<command>.textfsm` files here and optionally register them in `index`.

The auditor accepts two discovery modes:

1. `index` file with NTC syntax: `Template, Hostname, Platform, Command` plus mappings.
2. Direct filename convention, e.g. `cisco_ios_show_interfaces_trunk.textfsm`.

The default `--ntc-dir` is `Custom_Parsers/NTC`, resolved from the working directory or beside the script. A full official collection in `Custom_Parsers/NTC/templates/index` is also accepted.

Install: `python -m pip install ntc-templates textfsm`.

The example templates in this package are based on **illustrative CLI formats**. Several IOS-XE releases and chassis differ. Test each template with `--parser-test` and representative saved outputs before relying on the Excel results. The original Commands_Output.txt is always retained.

Example:
```
python Catalyst_Config_Auditor.py --parser-test "show interfaces trunk" --input examples/show_interfaces_trunk.txt --parser ntc
```
