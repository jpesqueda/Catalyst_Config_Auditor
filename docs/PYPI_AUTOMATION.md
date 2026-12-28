# Publicación automática en PyPI (Trusted Publishing)

Este repositorio utiliza el workflow `.github/workflows/publish-pypi.yml`.

El workflow publica solamente cuando se modifica el archivo `.github/RELEASE_VERSION` en la rama `main`. Subir el código o la documentación sin tocar ese marcador no publica una versión.

## Publicar v1.5.1

1. Actualizar código, tests y `pyproject.toml` con `version = "1.5.1"`.
2. Ejecutar tests, revisar seguridad y verificar la licencia.
3. Hacer commit a `main` y confirmar las pruebas de CI.
4. Como último commit, reemplazar el contenido de `.github/RELEASE_VERSION` por `1.5.1`.
5. GitHub Actions verifica la versión y la inexistencia del tag/PyPI release, ejecuta tests, construye wheel/sdist, publica en PyPI y crea un GitHub Release.

PyPI Trusted Publisher:
- Owner: `jpesqueda`
- Repository: `Catalyst_Config_Auditor`
- Workflow filename: `publish-pypi.yml`
- Environment name: `pypi`

No almacenar tokens de PyPI en GitHub. No modificar el marcador de publicación al subir actualizaciones comunes.

Enlaces:
- https://github.com/jpesqueda/Catalyst_Config_Auditor/actions
- https://pypi.org/project/catalyst-config-auditor/
