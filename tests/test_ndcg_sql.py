import unittest

from hybrid_lake.duck_arm import connect, score_ndcg, write_rankings
from hybrid_lake.scoring import ndcg_at_k


class NdcgSqlTests(unittest.TestCase):
    def test_sql_matches_the_hand_example(self):
        con = connect()
        con.execute(
            """
            CREATE TABLE qrels (query_id VARCHAR, doc_id VARCHAR, grade INTEGER);
            INSERT INTO qrels VALUES
                ('q', 'd1', 3),
                ('q', 'd2', 2),
                ('q', 'd4', 1);
            """
        )
        rows = [
            {"arm": "hand", "query_id": "q", "doc_id": "d1", "rank": 1, "score": 1.0},
            {"arm": "hand", "query_id": "q", "doc_id": "d3", "rank": 2, "score": 0.5},
            {"arm": "hand", "query_id": "q", "doc_id": "d2", "rank": 3, "score": 0.4},
            {"arm": "hand", "query_id": "q", "doc_id": "d4", "rank": 4, "score": 0.3},
        ]
        write_rankings(con, rows)
        found = score_ndcg(con, k=4)
        self.assertEqual(len(found), 1)
        expected = ndcg_at_k(
            ["d1", "d3", "d2", "d4"],
            {"d1": 3, "d2": 2, "d4": 1},
            k=4,
        )
        self.assertAlmostEqual(found[0]["ndcg"], expected, places=12)
        self.assertAlmostEqual(found[0]["ndcg"], 0.9304509197357168, places=12)
        con.close()
