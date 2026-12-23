import json
import logging

from ops_platform.logging_config import JsonFormatter, configure_logging, redact


def format_record(message: str, **extra) -> dict:
    record = logging.getLogger("test").makeRecord(
        "test", logging.INFO, __file__, 1, message, (), None, extra=extra
    )
    return json.loads(JsonFormatter().format(record))


def test_event_is_one_json_object_with_extra_fields():
    event = format_record("tarea iniciada", job_id="abc", attempt=2)
    assert event["level"] == "INFO" and event["message"] == "tarea iniciada"
    assert event["job_id"] == "abc" and event["attempt"] == 2


def test_credentials_are_masked_in_message_and_fields():
    fake_key = "sk-" + "a1B2c3D4" * 4
    event = format_record(f"clave {fake_key}", header=f"Bearer {'x' * 20}")
    assert fake_key not in json.dumps(event)
    assert "[REDACTED]" in event["message"] and event["header"] == "[REDACTED]"


def test_redact_leaves_normal_text_alone():
    assert redact("Ventas del trimestre: 1200 unidades") == "Ventas del trimestre: 1200 unidades"


def test_configure_logging_is_idempotent():
    configure_logging("WARNING")
    configure_logging("WARNING")
    assert len(logging.getLogger().handlers) == 1
