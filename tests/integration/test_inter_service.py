"""Scénario nominal : capsule-service et seal-service tournent tous les deux."""

from __future__ import annotations

import hashlib
import time
import unittest
import uuid
from datetime import datetime, timedelta

from capsule_api import call, deposit, utc_now


class InterServiceTest(unittest.TestCase):
    def test_deposit_is_sealed_by_seal_service(self) -> None:
        status, capsule = deposit(timedelta(days=1))

        self.assertEqual(status, 201)
        self.assertTrue(capsule["sealed"])
        self.assertRegex(capsule["commitment"], r"^[0-9a-f]{64}$")
        self.assertNotIn("message", capsule)

    def test_capsule_stays_sealed_before_unlock_date(self) -> None:
        status, capsule = deposit(timedelta(days=1))
        self.assertEqual(status, 201)

        status, problem = call("GET", f"/api/capsules/{capsule['id']}/content")

        self.assertEqual(status, 423)
        self.assertGreater(problem["secondsRemaining"], 0)

    def test_capsule_opens_after_unlock_date_with_matching_commitment(self) -> None:
        status, capsule = deposit(timedelta(seconds=2), message="Rendez-vous en 2030")
        self.assertEqual(status, 201)

        unlock_at = datetime.fromisoformat(capsule["unlockAt"].replace("Z", "+00:00"))
        time.sleep(max(0.0, (unlock_at - utc_now()).total_seconds()) + 1.5)
        status, opened = call("GET", f"/api/capsules/{capsule['id']}/content")

        self.assertEqual(status, 200)
        self.assertEqual(opened["message"], "Rendez-vous en 2030")
        salted = bytes.fromhex(opened["salt"]) + opened["message"].encode()
        self.assertEqual(hashlib.sha256(salted).hexdigest(), capsule["commitment"])

    def test_unknown_capsule_returns_not_found(self) -> None:
        status, problem = call("GET", f"/api/capsules/{uuid.uuid4()}")

        self.assertEqual(status, 404)
        self.assertEqual(problem["title"], "Capsule introuvable")

    def test_past_unlock_date_returns_bad_request(self) -> None:
        status, problem = deposit(timedelta(seconds=-60))

        self.assertEqual(status, 400)
        self.assertEqual(problem["title"], "Date d'ouverture invalide")


if __name__ == "__main__":
    unittest.main()
