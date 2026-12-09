"""Client HTTP minimal pour tester l'API publique depuis l'extérieur des conteneurs."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API_URL = os.environ.get(
    "CHRONOSEAL_API_URL", f"http://localhost:{os.environ.get('CAPSULE_HTTP_PORT', '8080')}"
)


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    request = Request(
        f"{API_URL}{path}", data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            try:
                return error.code, json.load(error)
            except ValueError:
                return error.code, {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def deposit(unlock_in: timedelta, message: str = "Bonjour le futur") -> tuple[int, dict]:
    unlock_at = utc_now() + unlock_in
    return call(
        "POST",
        "/api/capsules",
        {"title": "Test d'intégration", "message": message, "unlockAt": unlock_at.isoformat()},
    )
