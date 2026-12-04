import unittest
from unittest import mock

from hybrid_lake.qdrant_arm import QdrantStore


def _result(points, indexed, *, status="green", optimizer="ok"):
    return {
        "result": {
            "points_count": points,
            "indexed_vectors_count": indexed,
            "status": status,
            "optimizer_status": optimizer,
        }
    }


class WaitIndexedTests(unittest.TestCase):
    def _store(self, responses):
        class FakeStore(QdrantStore):
            def __init__(self):
                super().__init__("http://127.0.0.1:6335")
                self.responses = list(responses)

            def _json(self, method, path, body=None, timeout=120):
                if len(self.responses) > 1:
                    return self.responses.pop(0)
                return self.responses[0]

        return FakeStore()

    def test_zero_point_first_poll_then_settles(self):
        store = self._store(
            [
                _result(0, 0, status="yellow"),
                _result(100, 100),
            ]
        )
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            store.wait_indexed("c", timeout=5)

    def test_sparse_complete_dense_half_cannot_be_detected(self):
        # The REST count mixes slots. With sparse complete and dense half the
        # count can pass the point count. Green is the gate; the limitation is
        # documented, not hidden.
        store = self._store([_result(100, 150)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            store.wait_indexed("c", timeout=5)

    def test_green_with_incomplete_count_times_out(self):
        store = self._store([_result(100, 50)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            with self.assertRaises(Exception):
                store.wait_indexed("c", timeout=0.01)

    def test_yellow_optimizer_ok_times_out(self):
        store = self._store([_result(100, 100, status="yellow")])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            with self.assertRaises(Exception):
                store.wait_indexed("c", timeout=0.01)

    def test_explicit_target_is_the_lower_bound(self):
        store = self._store([_result(100, 100)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            store.wait_indexed("c", timeout=5, target=100)

    def test_explicit_target_above_count_times_out(self):
        store = self._store([_result(100, 100)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            with self.assertRaises(Exception):
                store.wait_indexed("c", timeout=0.01, target=200)


if __name__ == "__main__":
    unittest.main()
