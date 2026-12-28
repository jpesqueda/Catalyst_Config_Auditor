# Checklist — Publicación Catalyst Config Auditor v1.5.1

- [x] Actualizar código a v1.5.1, README y CHANGELOG.
- [x] Añadir el modo AIO, la CLI interactiva y argumentos avanzados ocultos.
- [x] Verificar 28 pruebas offline sobre el paquete fuente.
- [ ] Revisar permisos de distribución de los templates y sustituir la licencia provisional cuando se elija una licencia.
- [ ] Confirmar que no hay secretos reales ni respaldos de producción.
- [ ] Publicar primero el código en la rama main.
- [ ] Confirmar que los tests y build de GitHub Actions pasan.
- [ ] Cambiar .github/RELEASE_VERSION a 1.5.1 como commit final.
- [ ] Verificar resultado en PyPI y GitHub Release.

El workflow usa PyPI Trusted Publishing (OIDC); no requiere almacenar tokens en GitHub.
