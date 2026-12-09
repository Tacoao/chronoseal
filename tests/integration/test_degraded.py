"""Scénario dégradé : seal-service est arrêté, capsule-service tourne encore."""

from __future__ import annotations

import time
import unittest
from datetime import timedelta

from capsule_api import call, deposit

# Délai de connexion (2 s) et délai d'appel (3 s) de capsule-service, plus une marge.
MAX_RESPONSE_SECONDS = 6


class SealServiceDownTest(unittest.TestCase):
    def test_deposit_returns_service_unavailable_without_waiting(self) -> None:
        started = time.monotonic()
        status, problem = deposit(timedelta(days=1))
        elapsed = time.monotonic() - started

        self.assertEqual(status, 503)
        self.assertEqual(problem["title"], "Scellement indisponible")
        self.assertLess(elapsed, MAX_RESPONSE_SECONDS)

    def test_metadata_stay_readable(self) -> None:
        status, capsules = call("GET", "/api/capsules")

        self.assertEqual(status, 200)
        self.assertIsInstance(capsules, list)


if __name__ == "__main__":
    unittest.main()
