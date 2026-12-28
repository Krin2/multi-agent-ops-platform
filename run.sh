#!/usr/bin/env bash
# Arranca toda la plataforma con un comando: ./run.sh
# Prepara el .env si falta (con un JWT_SECRET aleatorio) y levanta Docker Compose.
set -euo pipefail
cd "$(dirname "$0")"

command -v docker >/dev/null || { echo "Falta Docker: https://docs.docker.com/get-docker/" >&2; exit 1; }

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Se creó .env a partir de .env.example."
fi

# JWT_SECRET aleatorio si está vacío.
if grep -qE '^JWT_SECRET=$' .env; then
  secret="$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 48)"
  sed -i.bak "s|^JWT_SECRET=$|JWT_SECRET=${secret}|" .env && rm -f .env.bak
  echo "Se generó un JWT_SECRET aleatorio."
fi

missing=()
for key in OPENAI_API_KEY PINECONE_API_KEY; do
  grep -qE "^${key}=.+" .env || missing+=("$key")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "Completa en .env: ${missing[*]} y vuelve a ejecutar ./run.sh" >&2
  exit 1
fi

docker compose up --build -d
echo "Esperando a que la API esté lista..."
for _ in $(seq 1 90); do
  if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then
    echo
    echo "Listo:"
    echo "  Interfaz   http://localhost:8000/        (cuentas demo en la pantalla de acceso)"
    echo "  API docs   http://localhost:8000/docs"
    echo "  Trazas     http://localhost:6006"
    echo "Detener: docker compose down"
    exit 0
  fi
  sleep 2
done
echo "La API no respondió a tiempo. Revisa: docker compose logs api worker ingest" >&2
exit 1