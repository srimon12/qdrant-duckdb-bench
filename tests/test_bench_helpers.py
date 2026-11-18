import unittest

import numpy as np

from hybrid_lake.duckdb_vss import _literal, HYBRID_SQL, RRF_K
from hybrid_lake.qdrant_bench import _method, _overlap, _recall


class DuckDbVssHelperTests(unittest.TestCase):
    def test_vector_literal_keeps_fixed_size(self):
        self.assertEqual(_literal(np.array([1.0, -2.5])), "[1.00000000,-2.50000000]")

    def test_recall_counts_top_ten_overlap(self):
        rows = [
            {"query_id": "0", "doc_id": str(index), "rank": index + 1}
            for index in range(10)
        ]
        self.assertEqual(_recall(rows, [[str(index) for index in range(10)]]), 1.0)
        self.assertEqual(
            _recall(rows, [[str(index) for index in range(5)] + ["x"] * 5]), 0.5
        )

    def test_hybrid_formula_matches_the_k2_label(self):
        self.assertEqual(RRF_K, 2)
        sql = HYBRID_SQL.format(vector="[0]", limit=10, prefetch=200, rrf_k=RRF_K)
        self.assertIn("1.0 / (2 + f.rank)", sql)
        self.assertIn("1.0 / (2 + d.rank)", sql)
        self.assertNotIn("1.0 / (1 +", sql)


class QdrantBenchHelperTests(unittest.TestCase):
    def test_method_parser(self):
        self.assertEqual(_method(["Finish main graph in time 4s with PiPNN"]), "PiPNN")
        self.assertEqual(_method(["Finish main graph in time 57s with HNSW"]), "HNSW")
        self.assertIsNone(_method([]))

    def test_overlap(self):
        left = [{"query_id": "q", "doc_id": str(index)} for index in range(10)]
        right = [{"query_id": "q", "doc_id": str(index)} for index in range(5, 15)]
        self.assertEqual(_overlap(left, right), 0.5)


if __name__ == "__main__":
    unittest.main()
