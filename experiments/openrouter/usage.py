"""Optional host-side measurement for serial runs with a dedicated OpenRouter key."""

import json
import time
from decimal import Decimal
from http.client import HTTPException, HTTPSConnection

from .config import HOST


def current_usage(key):
    # No redirects, no response bodies or key metadata in logs or reports.
    client = HTTPSConnection(HOST, timeout=10)
    try:
        client.request("GET", "/api/v1/key", headers={"Authorization": f"Bearer {key}"})
        response = client.getresponse()
        if response.status != 200:
            return None
        value = json.loads(response.read(), parse_float=Decimal)["data"]["usage"]
        if type(value) in (int, Decimal) and Decimal(value).is_finite() and value >= 0:
            return Decimal(value)
    except (HTTPException, OSError, KeyError, ValueError, TypeError):
        return None
    finally:
        client.close()
    return None


def settled_usage(key, before):
    """Wait for a positive increment and two confirmations. Stale isn't zero."""
    last, confirmations = before, 0
    for _ in range(8):
        time.sleep(2)
        value = current_usage(key)
        if value is None or value < last:
            return None
        confirmations = confirmations + 1 if value == last and value > before else 0
        if confirmations == 2:
            return value
        last = value
    return None


def begin(path, key):
    """Called in the Harbor host process only after the same-container check."""
    expected = path.read_text(encoding="ascii")
    value = current_usage(key)
    if value is None or (expected and value != Decimal(expected)):
        raise RuntimeError("OpenRouter usage missing or changed between trials")
    path.write_text(str(value), encoding="ascii")


class Meter:
    """Only the per-trial difference survives the temporary authentication directory."""

    def __init__(self):
        self.last = None
        self.delta = None

    def prepare(self, auth):
        self.delta = None
        auth.with_name("usage").write_text("" if self.last is None else str(self.last), encoding="ascii")

    def finish(self, auth, key):
        before = Decimal(auth.with_name("usage").read_text(encoding="ascii"))
        self.last = settled_usage(key, before)
        if self.last is not None:
            self.delta = float(self.last - before)
