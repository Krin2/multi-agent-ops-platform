"""`python -m ops_platform.api`: levanta la API con uvicorn."""

import uvicorn

from ops_platform.api.app import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=8000)  # noqa: S104 - corre en contenedor
