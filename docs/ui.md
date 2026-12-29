# Interfaz web

La interfaz es HTML, CSS y JavaScript sin dependencias ni paso de *build*; la API la sirve en
`/ui/` (y `/` redirige allí). Los archivos viven en `src/ops_platform/api/static/`.

| Login (claro, español) | Selector de idioma |
|---|---|
| ![Login](screenshots/01-login-es-claro.png) | ![Selector de idioma](screenshots/02-selector-idioma.png) |

| Usuario (oscuro, inglés) | Aprobaciones (admin) |
|---|---|
| ![Tareas](screenshots/05-usuario-en-oscuro.png) | ![Aprobaciones](screenshots/07-admin-aprobaciones.png) |

![Base de conocimiento](screenshots/09-admin-conocimiento.png)

## Vistas por rol

| Vista | `user` | `admin` |
|---|:-:|:-:|
| **Tareas**: enviar consultas, ver estado y respuesta (se actualiza sola) | sus tareas | todas |
| **Aprobaciones**: órdenes pendientes con producto, cantidad, costo y plazo; aprobar o rechazar con comentario | — | ✔ |
| **Conocimiento**: fragmentos, versión, estado de cada almacén vectorial y botón *Reindexar* | — | ✔ |

La pantalla de acceso incluye botones de **acceso rápido** para las cuentas demo (ver
[auth.md](auth.md)); aparecen solo si el servidor tiene cuentas demo configuradas.

## Tema e idioma

- **Tema** claro/oscuro con variables CSS; por defecto sigue la preferencia del sistema y se
  recuerda la elección.
- **Idioma**: español por defecto. El selector muestra la bandera (SVG, porque Windows no dibuja
  banderas emoji) y se construye a partir de un registro. El idioma elegido también se envía con
  cada consulta (`language`): la respuesta del equipo de agentes y los textos del sistema salen en
  ese idioma. Una tarea ya enviada conserva el idioma con el que se creó.
- **Repreguntar**: una tarea completada o rechazada tiene el botón *Repreguntar sobre esto*; las
  consultas siguientes se envían con su `conversation_id`, mantienen el contexto y se marcan con ↳.
  Un aviso sobre el formulario indica la conversación activa y *Nuevo tema* la deja.
- **Consumo**: cada tarea muestra sus tokens y, si hay precios configurados, su costo en dólares.
- **Ejemplo con aprobación**: el tercer ejemplo de la vista de tareas lleva la etiqueta *Requiere
  aprobación* y genera un ticket para el administrador (recorrido en el [README](../README.md#probar-una-aprobación-paso-a-paso)).

### Añadir un idioma

1. Copiar `static/i18n/es.json` a `static/i18n/<código>.json` y traducir los valores.
2. Añadir la bandera como `static/flags/<bandera>.svg`.
3. Añadir una línea a `LANGUAGES` en `static/js/i18n.js`.
4. Añadir el idioma a `LANGUAGES` y una traducción por clave a `MESSAGES` en
   `src/ops_platform/languages.py` (textos del sistema y prompts).

Las pruebas (`tests/test_ui.py` y `tests/test_languages.py`) fallan si a algún idioma le faltan
claves, su bandera o los textos del sistema.

## Seguridad

- Todo texto dinámico entra con `textContent`; una prueba prohíbe `innerHTML`/`eval` en el código.
- `Content-Security-Policy: default-src 'self'` (sin scripts ni estilos en línea),
  `X-Content-Type-Options: nosniff` y `frame-ancestors 'none'`.
- El token JWT se guarda en `sessionStorage`: se descarta al cerrar la pestaña. Un `401` cierra la
  sesión.

## Capturas reproducibles

`node scripts/ui_walkthrough.mjs docs/screenshots` recorre la interfaz con Chrome (protocolo CDP) y
genera las capturas; requiere la API y el worker en marcha.