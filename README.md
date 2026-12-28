# Catalyst Config Auditor v1.5.1

## Novedades de v1.5.1

- Ejecuta `catalyst-auditor` sin argumentos para abrir el menú interactivo (opciones 1 a 6 y salir).
- Nuevo `-AIO` / `--aio` / `--all-in-one`: backup, comandos show, Excel y extracción de `var_main.yaml` y `var_interfaces.yaml` en una sola recolección SSH por dispositivo.
- Las opciones avanzadas siguen disponibles pero están ocultas del `--help` principal. Consulta `docs/ADVANCED_OPTIONS.md`.
- `--create-full` utiliza los YAML ya generados por AIO sin sobrescribir tus cambios; crea los Jinja2 faltantes.
- No se generan logs salvo con `--logs`.

```powershell
py -m pip install --upgrade catalyst-config-auditor
catalyst-auditor --version
catalyst-auditor
catalyst-auditor -hf hosts.txt -AIO -u admin
```

> **Seguridad:** las operaciones SSH son de lectura; los archivos YAML pueden contener secretos del running-config y no deben publicarse en repositorios.

---


Automatización de Cisco Catalyst IOS-XE para **recolección SSH de solo lectura**, exportación Excel offline y generación de archivos YAML/Jinja2 y borradores de configuración. Funciona en Windows con Python 3.10+. El script **no aplica configuraciones** a dispositivos.

## Instalación

```powershell
py -m pip install catalyst-config-auditor
catalyst-auditor --version
catalyst-auditor --help
```

Para desarrollar desde este repositorio:

```powershell
py -m pip install -e .
```

También funciona el lanzador `python Catalyst_Config_Auditor.py --help`.

## Cinco modos

| Modo | Red | Función |
|---|---|---|
| `--collect` | SSH | Recopila running-config y comandos de `cmd.txt`; incluye `show interfaces status` para detectar interfaces sin configuración explícita. |
| `--backup-only` | SSH | Guarda únicamente `<hostname>_running_Config.txt`. |
| `--excel` | Offline | Crea un .xlsx junto al `Commands_Output.txt`, una hoja por comando, columnas estructuradas cuando existe parser y una columna RAW cuando no. |
| `--create` | Offline | Renderiza cualquier Jinja2 + YAML. Solicita rutas de interfaces cuando el template las incluye. |
| `--create-full` | Offline | Genera YAML, Jinja2 y `<hostname>_NEW_CONFIG.txt` a partir de los backups/variables. |

## Ejemplos en PowerShell

```powershell
catalyst-auditor -ho 192.0.2.10 --collect -u labuser --cmd-file cmd.txt
catalyst-auditor -ho 192.0.2.10 --backup-only -u labuser
catalyst-auditor --excel --input "C:\Backups\SW01\Commands_Output.txt" --parser auto
catalyst-auditor --create --template "C:\Templates\main.j2" --variables "C:\Variables\var_main.yaml"
catalyst-auditor --create-full --from-config "C:\Backups\SW01\SW01_running_Config.txt"
```

La variable `interface_inventory` se obtiene de `show interfaces status` guardado o de `--interfaces-file`; el running-config por sí solo no permite conocer interfaces físicas sin bloques. Los defaults de interfaces (descripción, VLAN access, VLAN voice y modo) son editables en `variables_selection.yaml`.

`arp_trust` se conserva cuando está presente. La variable anterior `arp_limit_rate` ya no se genera. El modo `--create-full` conserva trunks y routed sin convertirlos automáticamente en access. El nombre de la configuración resultante es `hostname_NEW_CONFIG.txt`.

Por defecto, no se crean logs: utiliza `--logs` para habilitarlos.

## Parsers de comandos

`--parser {auto,ttp,ntc,custom,raw}` permite parsear las salidas `show` offline usando TTP, TextFSM/NTC o parsers Python integrados. Puedes indicar una carpeta externa con `--ntc-dir` o `--parser-dir`. Si un comando no se puede parsear, se guarda su salida original en una sola columna RAW de Excel.

## Seguridad y publicación

No subas configuraciones de producción, credenciales ni datos de inventario a GitHub. El script es de solo lectura en los equipos; los archivos generados son borradores que requieren revisión humana antes de su uso.

El workflow `.github/workflows/publish-pypi.yml` publica en PyPI mediante OIDC cuando se actualiza deliberadamente `.github/RELEASE_VERSION` en la rama main. Requiere configurar una vez el Trusted Publisher en PyPI; consulta `docs/PYPI_AUTOMATION.md`.

**Licencia:** todavía no se ha concedido una licencia open-source; consulta `LICENSE` antes de redistribuir el código.
