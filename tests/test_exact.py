import unittest

import numpy as np

from hybrid_lake import exact


class ExactTests(unittest.TestCase):
    def setUp(self):
        self.vectors = np.array(
            [
                [1.0, 0.0],
                [0.9, 0.1],
                [0.0, 1.0],
            ],
            dtype=np.float32,
        )
        self.doc_ids = ["a", "b", "c"]

    def test_top_k_orders_by_cosine(self):
        found = exact.exact_top_k(self.vectors, self.doc_ids, np.array([1.0, 0.0]), k=2)
        self.assertEqual(found, ["a", "b"])

    def test_zero_vector_does_not_divide_by_zero(self):
        found = exact.exact_top_k(self.vectors, self.doc_ids, np.zeros(2), k=1)
        self.assertEqual(len(found), 1)

    def test_sample_is_stable_and_bounded(self):
        ids = [str(index) for index in range(10)]
        self.assertEqual(exact.sample_query_ids(ids, 3), exact.sample_query_ids(ids, 3))
        self.assertEqual(len(exact.sample_query_ids(ids, 3)), 3)
        self.assertEqual(exact.sample_query_ids(ids, 0), ids)

    def test_dense_recall_compares_top_k(self):
        query_vectors = {"q1": np.array([1.0, 0.0])}
        rankings = [
            {
                "arm": "qdrant_dense",
                "split": "test",
                "query_id": "q1",
                "doc_id": "a",
                "rank": 1,
                "score": 1.0,
            },
            {
                "arm": "qdrant_dense",
                "split": "test",
                "query_id": "q1",
                "doc_id": "c",
                "rank": 2,
                "score": 0.5,
            },
        ]
        found = exact.dense_recall(
            self.vectors,
            self.doc_ids,
            query_vectors,
            rankings,
            arms=("qdrant_dense",),
            query_ids=["q1"],
            k=2,
        )
        self.assertEqual(found["arms"]["qdrant_dense"]["recall_at_k"], 0.5)


if __name__ == "__main__":
    unittest.main()
