# TTP templates

Optional Text Template Parser templates from v1.3.8. Use the filenames `show_<command>.ttp`. These parsers run before NTC in auto mode **except** that proven built-in Python parsers for certain tables are preferred to avoid partial multi-section output.

Test with `--parser-test "show ip arp" --input examples/show_ip_arp.txt --parser ttp`.
Outputs vary by IOS-XE version; treat the supplied patterns as starting points, not guaranteed full coverage.
