import logging

from ops_platform.logging_config import configure_logging


def test_http_clients_are_quiet_unless_debugging():
    configure_logging("INFO")
    assert logging.getLogger("httpx").level == logging.WARNING
    configure_logging("DEBUG")
    assert logging.getLogger("httpx").level == logging.DEBUG
    configure_logging("INFO")
