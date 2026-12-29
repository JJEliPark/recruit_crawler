"""Unit tests for SqliteStateStore lifecycle transitions and DriftDetector."""

from __future__ import annotations

import unittest

from recruit_crawler.core.models import ChangeStatus, JobPosting
from recruit_crawler.pipeline.drift import DriftDetector
from recruit_crawler.pipeline.state_store import SqliteStateStore


def _make_posting(ext_id: str, title: str) -> JobPosting:
    return JobPosting(
        source="unit_src",
        external_id=ext_id,
        title=title,
        company="Unit Co",
        url=f"https://unit.example.invalid/jobs/{ext_id}",
    )


class StateStoreAndDriftTests(unittest.TestCase):
    def test_state_transitions_new_unchanged_updated_closed(self) -> None:
        with SqliteStateStore(":memory:") as store:
            p1 = _make_posting("1", "Backend Engineer")
            p2 = _make_posting("2", "Data Engineer")

            res1, closed1 = store.reconcile("unit_src", [p1, p2])
            self.assertEqual([s for _, s in res1], [ChangeStatus.NEW, ChangeStatus.NEW])
            self.assertEqual(closed1, [])

            res2, closed2 = store.reconcile("unit_src", [p1, p2])
            self.assertEqual([s for _, s in res2], [ChangeStatus.UNCHANGED, ChangeStatus.UNCHANGED])
            self.assertEqual(closed2, [])

            p1_updated = _make_posting("1", "Senior Backend Engineer")
            res3, closed3 = store.reconcile("unit_src", [p1_updated])
            self.assertEqual([s for _, s in res3], [ChangeStatus.UPDATED])
            self.assertEqual([c.external_id for c in closed3], ["2"])

            # Drift guard: allow_close=False must preserve existing active postings
            res4, closed4 = store.reconcile("unit_src", [], allow_close=False)
            self.assertEqual(res4, [])
            self.assertEqual(closed4, [])

    def test_drift_detector_threshold(self) -> None:
        detector = DriftDetector(failure_threshold=0.2)
        self.assertFalse(detector.evaluate(0, 0).detected)
        self.assertFalse(detector.evaluate(10, 1).detected)
        self.assertTrue(detector.evaluate(10, 2).detected)
        self.assertTrue(detector.evaluate(3, 2).detected)


if __name__ == "__main__":
    unittest.main()
