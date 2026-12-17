# Publicación automática en PyPI — Catalyst Config Auditor

Repositorio: `jpesqueda/Catalyst_Config_Auditor`
Workflow: `.github/workflows/publish-pypi.yml`
PyPI: `catalyst-config-auditor`
Comando instalable: `catalyst-auditor`

## Primera configuración: PyPI Trusted Publisher (una sola vez)

En PyPI, abre **Your projects → catalyst-config-auditor → Manage → Publishing → Add a new publisher → GitHub**.

Introduce exactamente:

| Campo | Valor |
|---|---|
| Owner / organization | `jpesqueda` |
| Repository | `Catalyst_Config_Auditor` |
| Workflow filename | `publish-pypi.yml` |
| Environment name | `pypi` |

Crea, si hace falta, el environment `pypi` en **GitHub → Repository Settings → Environments**. Puedes exigir una aprobación manual o restringirlo a la rama `main`. El nombre debe coincidir exactamente con PyPI. **No guardes un token de PyPI en GitHub**: el workflow usa OpenID Connect (Trusted Publishing).

Documentación oficial:
- https://docs.pypi.org/trusted-publishers/adding-a-publisher/
- https://docs.pypi.org/trusted-publishers/using-a-publisher/

## Publicar una nueva versión

La publicación es deliberadamente **bajo demanda**: cambiar archivos o hacer push de código común **NO** publica PyPI.

1. Preparar el nuevo código, los tests, `README.md` y `CHANGELOG.md`.
2. Asegurar que la raíz contiene un `pyproject.toml` válido y el paquete `src/catalyst_config_auditor/` correspondiente. **En el repositorio actual faltan: deben añadirse antes de la primera ejecución de este workflow.**
3. Cambiar `[project].version` en `pyproject.toml` a un número nuevo que no exista en PyPI (por ejemplo, `1.5.0`).
4. Ejecutar las pruebas offline, crear wheel/sdist y revisar que la distribución no contiene configuraciones reales ni contraseñas.
5. Hacer commit del código y los metadatos en `main` **sin tocar todavía el marcador**.
6. Como **último commit**, crear o modificar el archivo `.github/RELEASE_VERSION` con **solo la versión**, por ejemplo:

   ```text
   1.5.0
   ```

7. Ese último push a `main` ejecuta automáticamente `.github/workflows/publish-pypi.yml`.

## Lo que hace GitHub Actions

1. Verifica que el número del marcador coincide con `[project].version` de `pyproject.toml`.
2. Rechaza una versión que ya existe en PyPI o un tag `vX.Y.Z` duplicado.
3. Instala el paquete, ejecuta tests offline, construye `wheel` y `sdist`, y valida ambas distribuciones con Twine.
4. Publica en PyPI usando OIDC / Trusted Publishing, con el environment `pypi`.
5. **Solo después de publicar** crea el GitHub Release `vX.Y.Z` y adjunta los archivos construidos.

Los resultados se consultan en **GitHub → Actions → Publish to PyPI** y en:
- https://pypi.org/project/catalyst-config-auditor/
- https://github.com/jpesqueda/Catalyst_Config_Auditor/releases

Si los tests fallan, la publicación no se realiza. Si falla Trusted Publishing, configura el publisher de PyPI antes de reintentar. Un error tras subir a PyPI puede requerir crear solamente el GitHub Release, porque PyPI no permite volver a subir los mismos archivos de una misma versión.

## Importante

- **No crees `.github/RELEASE_VERSION` ahora** si no deseas publicar una versión.
- La primera publicación desde el repositorio necesita que el código actualizado esté empaquetado correctamente en `pyproject.toml` y `src/`.
- El workflow NO publica por cada push, ni cambia versiones automáticamente: la versión se define al preparar la publicación autorizada.
- No uses la misma versión en PyPI dos veces.
- El workflow necesita permiso `Actions` para ejecutar; el GitHub Release necesita permiso `contents: write`, ya configurado a nivel de job.
- No se requieren `PYPI_TOKEN`, `TWINE_USERNAME` ni `TWINE_PASSWORD`.
