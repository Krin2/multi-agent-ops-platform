# Autenticación y roles

## Roles

| Acción | `user` | `admin` |
|---|:-:|:-:|
| Enviar consultas (`POST /tasks`) | ✔ | ✔ |
| Ver sus tareas | ✔ | ✔ |
| Ver las tareas de otros | ✘ | ✔ |
| Aprobar o rechazar órdenes (`POST /tasks/{id}/approve`) | ✘ | ✔ |
| Gestionar la base de conocimiento (reindexar) | ✘ | ✔ |

Para un usuario, la tarea de otro **no existe** (`404`, no `403`): no se revela su presencia.

## Cómo funciona

- Contraseñas con **Argon2** (`pwdlib`), con sal; nunca en texto plano ni en logs.
- **JWT** HS256 firmado con `JWT_SECRET` (mínimo 32 caracteres), con `sub` (id de usuario), `role` y
  vencimiento (`JWT_EXPIRE_MINUTES`). El token **no lleva el correo**: ni el id de usuario que
  llega a logs y trazas permite identificar a la persona.
- Se rechazan tokens manipulados, vencidos, sin `exp`/`role`, con rol desconocido o sin firma.
- Login con respuesta idéntica para correo inexistente y contraseña errónea, y con verificación de
  hash en ambos casos para no filtrar qué cuentas existen por el tiempo de respuesta.
- Flujo OAuth2 de contraseña (`/auth/token`): el botón **Authorize** de `/docs` funciona.
- Usuarios en Redis (`user:{correo}`); el correo se normaliza a minúsculas.

## Cuentas demo

Con `DEMO_*` definidas en `.env`, la API crea al arrancar (idempotente) una cuenta por rol. Valores de
`.env.example`:

| Rol | Correo | Contraseña |
|---|---|---|
| admin | `admin@demo.local` | `demo-admin-2026` |
| user | `user@demo.local` | `demo-user-2026` |

Son credenciales **solo de demostración**, sin acceso a nada fuera del proyecto. `GET
/auth/demo-accounts` las expone para los botones de acceso rápido de la pantalla de login; si no
se definen las variables, la lista va vacía y no se crea ninguna cuenta. **En un despliegue real,
no se definen.**