# Catalyst Config Auditor — Project Context

- Project: Catalyst Config Auditor
- Current Version: 1.5.0
- Repository: jpesqueda/Catalyst_Config_Auditor
- PyPI distribution: catalyst-config-auditor
- Command: catalyst-auditor
- Python: >=3.10
- Environment: Windows PowerShell or supported Python OS
- Core: read-only SSH collection (Netmiko), YAML (PyYAML), Jinja2 rendering
- Excel: Python stdlib ZIP/XML; optional TTP/NTC/Custom parsers and RAW fallback
- Modes: --collect, --backup-only, --excel, --create, --create-full
- CLI output: concise; logging only with --logs
- Interface extraction: all physical ports from status inventory, with configurable access defaults; do not invent unobserved ports
- Generate: var_main.yaml, var_interfaces.yaml, template_main.j2, template_interfaces.j2, hostname_NEW_CONFIG.txt
- Preserve trunk and routed interfaces; omit arp_limit_rate; include arp_trust only when present
- Tests: python -m unittest discover -s tests -v
- Build: python -m build; python -m twine check dist/*
- Release gate: .github/RELEASE_VERSION changed in main, matching pyproject.toml
- Security: NEVER commit actual switch backups, passwords, or sensitive inventory
