"""Reload credential data without evaluating shell expressions or replacing process settings."""

import os
import re
import threading
from pathlib import Path

_lock = threading.Lock()
_original = {}


def reload_providers():
    directory = os.getenv("PB_PROVIDER_DIR")
    if not directory:
        return
    with _lock:
        values = {}
        for line in (Path(directory) / ".env").read_text(encoding="utf-8").split("\n"):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if (
                not sep
                or key in values
                or key.startswith(("PB_", "PROFILE_", "PYTHON", "LD_"))
                or not re.fullmatch(
                    r"MODEL_ID|SUMMARY_MODEL_ID|[A-Z][A-Z0-9_]{0,79}_(KEY|TOKEN|SECRET)", key
                )
                or value != value.strip()
                or "\0" in value
            ):
                raise ValueError("Invalid provider configuration")
            values[key] = value
        for key in _original.keys() - values.keys():
            old = _original.pop(key)
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        for key, value in values.items():
            _original.setdefault(key, os.getenv(key))
            os.environ[key] = value
