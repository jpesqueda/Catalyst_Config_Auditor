# Security guidance

This utility connects to network devices and may read sensitive running configurations and operational outputs. **It never deploys configuration to a switch.**

- Do not upload `output/`, `Backups/`, `Variables/`, logs, unsanitized command outputs, credentials, switch inventory, generated YAML or config files to GitHub.
- `variables_selection.yaml` may set `include_passwords: true` for BGP neighbors. Generated variables can therefore contain live secrets. Disable extraction where unnecessary and protect local outputs.
- Use `.gitignore` as a safety net; GitHub web uploads and forced Git staging may still include secrets. Review files before committing.
- If a secret is accidentally pushed, rotate it and remove it from Git history; simply deleting it in the latest commit is insufficient.
- Keep Netmiko, Jinja2, PyYAML and parsing dependencies updated in the local environment.
- Never run generated configurations against production without peer review and a controlled change plan.
