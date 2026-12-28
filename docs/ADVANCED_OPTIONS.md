# Opciones avanzadas — Catalyst Config Auditor v1.5.1

Los siguientes argumentos se han ocultado de --help, pero conservan su función para automatizaciones existentes:

| Opción | Uso |
| --- | --- |
| --input-dir DIR | Excel desde varios Commands_Output.txt de forma recursiva. |
| --parser auto/ttp/ntc/custom/raw | Selección del motor de parsing. |
| --ntc-dir DIR | Templates NTC/TextFSM externos. |
| --parser-dir DIR | Templates TTP externos. |
| --from-config FILE | Running-config local para --create-full. |
| --selection FILE | YAML de selección y defaults de interfaces. |
| --interfaces-file TXT | Inventario manual cuando no existe show interfaces status. |
| --refresh-assets | Regeneración explícita con --overwrite. |
| --template FILE | Ruta de template principal para --create. |
| --variables FILE | Ruta de YAML principal. |
| --interface-template FILE | Jinja2 de interfaces. |
| --interface-vars FILE | YAML de interfaces. |
| --extra-vars FILE | Variables extra; se puede repetir. |
| --model MODEL | Pista opcional del modelo del dispositivo. |
| --debug | Mostrar traceback completo al fallar. |

## Ejemplos

```powershell
catalyst-auditor --excel --input-dir "D:\Backups\Cat9k" --parser auto
catalyst-auditor --create --template "D:\Templates\template_main.j2" --variables "D:\Vars\var_main.yaml" --interface-template "D:\Templates\template_interfaces.j2" --interface-vars "D:\Vars\var_interfaces.yaml"
catalyst-auditor -ho SW01 --create-full --refresh-assets --overwrite
catalyst-auditor --create-full --from-config "D:\Backups\SW01\SW01_running_Config.txt" --interfaces-file "D:\Backups\SW01\ports.txt"
```

En la versión v1.5.1, -AIO extrae YAML sin producir templates Jinja2. No se generan logs sin --logs. La herramienta no ejecuta comandos de configuración en switches.
