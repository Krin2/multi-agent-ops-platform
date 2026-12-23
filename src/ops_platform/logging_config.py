"""Logging estructurado (una línea JSON por evento) con enmascarado de credenciales."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime

_SECRET_RX = re.compile(
    r"(sk-(?:ant-|proj-)?[A-Za-z0-9_-]{8,}|pcsk_[A-Za-z0-9_]{8,}|tvly-[A-Za-z0-9_-]{8,}"
    r"|Bearer\s+[A-Za-z0-9._-]{8,})"
)
# Atributos propios de LogRecord: el resto de `extra=` se vuelca como campos del evento.
_STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


def redact(text: str) -> str:
    """Reemplaza cualquier cosa con forma de credencial."""
    return _SECRET_RX.sub("[REDACTED]", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD:
                event[key] = redact(value) if isinstance(value, str) else value
        if record.exc_info:
            event["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(event, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Deja un único handler JSON en el logger raíz (idempotente)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Los clientes HTTP y los SDK registran cada petición en INFO: se silencian salvo en DEBUG.
    noisy = logging.DEBUG if level == "DEBUG" else logging.WARNING
    for name in ("httpx", "httpx2", "httpcore", "openai", "anthropic", "pinecone", "chromadb"):
        logging.getLogger(name).setLevel(noisy)
