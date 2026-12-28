# Catalyst Config Auditor — Project Context

Current Version: **1.5.1**

Environment: Windows 10/11, Python >=3.10, Netmiko, PyYAML, Jinja2, TTP and TextFSM; no Genie/pyATS dependency. Distribution: catalyst-config-auditor. Executable: catalyst-auditor.

Modes: --collect, --backup-only, --excel, --create, --create-full, -AIO / --aio / --all-in-one. Running without options opens an interactive numbered menu that loops until Exit. CLI remains scriptable. Advanced options are hidden from --help but still supported.

-AIO: one read-only SSH session per device; save running-config, Commands_Output.txt, Excel and the YAML pair var_main.yaml and var_interfaces.yaml. AIO does not render configurations or generate templates.

Interfaces: enumerate all physical ports using saved show interfaces status or --interfaces-file. No fabricated ports. Apply configurable defaults for access ports (description Change Me!, access_vlan 1, voice_vlan 2, mode access); routed and trunk preserved. Do not output arp_limit_rate; arp_trust only when configured.

--create-full: use main+interface YAML and Jinja2; after AIO, create only missing templates and preserve existing YAML edits. Generated filename hostname_NEW_CONFIG.txt.

Logging: off by default; only --logs creates log files. --overwrite is opt-in. No device configuration deployment. Never commit real running-config or credentials.

Release: GitHub Actions workflow .github/workflows/publish-pypi.yml publishes to PyPI only on .github/RELEASE_VERSION change. Check tests and packaging before modifying marker.
