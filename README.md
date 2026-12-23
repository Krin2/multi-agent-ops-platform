# Multi-Agent Ops Platform

Plataforma multi-agente asíncrona para análisis e investigación: un supervisor coordina agentes especializados que consultan una base de conocimiento mediante RAG híbrido, con una API documentada, aprobación humana de acciones críticas, estado persistente y trazas de cada ejecución.

> **Estado:** en desarrollo. El plan de trabajo está en [docs/PLAN.md](docs/PLAN.md) y la organización del código en [docs/architecture.md](docs/architecture.md).

## Desarrollo

Requiere Python 3.12 o superior.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env          # completar las claves; .env no se versiona
.\scripts\setup-hooks.ps1            # activa el escaneo de secretos en cada commit
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m ruff check .
```

Nunca se versionan credenciales: `.env` está excluido y `scripts/check_secrets.py` bloquea cualquier commit que contenga algo con forma de clave.
