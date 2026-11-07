"""
Bitwarden wrapper for Ondemand workers.

Thin facade over t_vault that suppresses transient urllib3 connection warnings
produced while the Bitwarden CLI server is starting up (expected during bw_connect).
Robots should import from here instead of importing t_vault directly.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any, Optional


@contextlib.contextmanager
def _quiet_urllib3():
    """Raise urllib3 log level to ERROR for the duration of the block."""
    loggers = [
        logging.getLogger("urllib3"),
        logging.getLogger("urllib3.connectionpool"),
    ]
    original = [(lg, lg.level) for lg in loggers]
    for lg in loggers:
        lg.setLevel(logging.ERROR)
    try:
        yield
    finally:
        for lg, level in original:
            lg.setLevel(level)


def bw_connect() -> None:
    """Connect and unlock Bitwarden using BW_CLIENTID / BW_CLIENTSECRET / BW_PASSWORD env vars.

    Suppresses the urllib3 connection-refused warnings that appear while the
    Bitwarden CLI server is warming up — those retries are expected and handled
    internally by t_vault.
    """
    from t_vault import bw_login_from_env
    with _quiet_urllib3():
        bw_login_from_env()


def _keep_out_of_telemetry(item: Any) -> None:
    """Register the item's credentials with ondemand-obs, which scrubs them by
    value from every HTTP body it records. By value because a client portal's
    password field can be called anything. The username stays: it is usually a
    CPF or e-mail, which bodies legitimately carry. Custom fields all go: their
    names say nothing reliable about whether they are secret."""
    try:
        from ondemand_obs import register_secret
    except ImportError:
        return
    register_secret(getattr(item, "password", None))
    register_secret(getattr(item, "totp_key", None))
    for value in (getattr(item, "fields", None) or {}).values():
        register_secret(value)


def bw_get_item(item_name: str, collection_name: Optional[str] = None) -> Any:
    """Get a vault item by name. Requires bw_connect() to have been called first."""
    from t_vault import bw_get_item as _bw_get_item
    item = _bw_get_item(item_name, collection_name)
    try:
        _keep_out_of_telemetry(item)
    except Exception:
        # Observability must never stop a robot from getting its credentials.
        pass
    return item
