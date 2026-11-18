import unittest
from unittest import mock

from hybrid_lake.qdrant_arm import QdrantStore, dense_vector_count


def _result(points, indexed, *, dense=True, sparse=False):
    params = {
        "vectors": {"dense": {"size": 4, "distance": "Cosine"}} if dense else {},
        "sparse_vectors": {"sparse": {}} if sparse else {},
    }
    return {
        "result": {
            "points_count": points,
            "indexed_vectors_count": indexed,
            "status": "green",
            "optimizer_status": "ok",
            "config": {"params": params},
        }
    }


class VectorSlotTests(unittest.TestCase):
    def test_dense_collection_has_one_slot(self):
        self.assertEqual(dense_vector_count(_result(10, 10)["result"]), 1)

    def test_sparse_slot_is_not_counted(self):
        self.assertEqual(
            dense_vector_count(_result(10, 20, sparse=True)["result"]), 1
        )

    def test_named_dense_vectors_count_each_dense_slot(self):
        body = {
            "config": {
                "params": {
                    "vectors": {"a": {}, "b": {}},
                    "sparse_vectors": {"s": {}},
                }
            }
        }
        self.assertEqual(dense_vector_count(body), 2)

    def test_sparse_only_has_no_dense_slot(self):
        body = {"config": {"params": {"sparse_vectors": {"s": {}}}}}
        self.assertEqual(dense_vector_count(body), 0)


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

    def test_multi_vector_waits_for_dense_slots_only(self):
        # 100 dense + sparse points: 195 indexed because 5 sparse vectors are
        # absent. Dense is complete, green, so this passes.
        store = self._store(
            [
                _result(100, 90, sparse=True),
                _result(100, 195, sparse=True),
            ]
        )
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            store.wait_indexed("c", timeout=5)

    def test_dense_only_returns_at_points(self):
        store = self._store([_result(100, 100)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            store.wait_indexed("c", timeout=5)

    def test_incomplete_dense_index_times_out(self):
        store = self._store([_result(100, 50, sparse=True)])
        with mock.patch("hybrid_lake.qdrant_arm.time.sleep", lambda _seconds: None):
            with self.assertRaises(Exception):
                store.wait_indexed("c", timeout=0.01)


if __name__ == "__main__":
    unittest.main()
