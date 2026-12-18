import unittest

from hybrid_lake.native import batch_summary, _ranked_map
from hybrid_lake.qdrant_arm import request_delta


class RequestDeltaTests(unittest.TestCase):
    def test_counts_only_matching_successful_requests(self):
        before = {
            "rest": {
                "responses": {
                    "GET /collections": {"200": {"count": 4}},
                    "POST /collections/c/points/query/batch": {"200": {"count": 1}},
                }
            },
            "grpc": {"responses": {}},
        }
        after = {
            "rest": {
                "responses": {
                    "GET /collections": {"200": {"count": 9}},
                    "POST /collections/c/points/query/batch": {"200": {"count": 2}},
                    "POST /collections/c/points/query/batch_bad": {"200": {"count": 7}},
                }
            },
            "grpc": {"responses": {}},
        }
        found = request_delta(before, after, protocol="rest", match="/points/query/batch")
        self.assertEqual(found["delta"], 1)

    def test_counts_grpc_batch(self):
        before = {"grpc": {"responses": {"/qdrant.Points/QueryBatch": {"0": {"count": 2}}}}}
        after = {
            "grpc": {
                "responses": {
                    "/qdrant.Points/QueryBatch": {
                        "0": {"count": 5},
                        "13": {"count": 9},
                    },
                    "/qdrant.Points/Query": {"0": {"count": 50}},
                }
            }
        }
        found = request_delta(before, after, protocol="grpc", match="/qdrant.Points/QueryBatch")
        self.assertEqual(found["delta"], 3)


class BatchSummaryTests(unittest.TestCase):
    def test_rows_match_single_after_tie_break_and_records_evidence(self):
        single = [
            {"query_id": "q", "doc_id": "b", "score": 1.0, "rank": 1},
            {"query_id": "q", "doc_id": "a", "score": 1.0, "rank": 2},
        ]
        batch = [
            {"query_id": "q", "doc_id": "a", "score": 1.0, "rank": 1},
            {"query_id": "q", "doc_id": "b", "score": 1.0, "rank": 2},
        ]
        evidence = {"protocol": "grpc", "match": "/qdrant.Points/QueryBatch", "delta": 1}
        found = batch_summary(
            batch,
            10.0,
            queries=1,
            single_rows=single,
            limit=2,
            evidence=evidence,
        )
        self.assertTrue(found["matches_single"])
        self.assertEqual(found["rows"], 2)
        self.assertEqual(found["calls"], 1)
        self.assertEqual(found["server_evidence"]["delta"], 1)
        self.assertEqual(_ranked_map(batch, 2), {"q": ["a", "b"]})


if __name__ == "__main__":
    unittest.main()
