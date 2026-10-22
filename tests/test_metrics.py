import unittest

from hybrid_lake.duck_arm import connect, score_metrics, write_rankings
from hybrid_lake.scoring import mrr_at_k, ndcg_at_k, recall_at_k


class MetricsSqlTests(unittest.TestCase):
    def test_sql_matches_python_on_ndcg_recall_and_mrr(self):
        con = connect()
        con.execute(
            """
            CREATE TABLE qrels (query_id VARCHAR, doc_id VARCHAR, grade INTEGER);
            INSERT INTO qrels VALUES
                ('q1', 'd1', 3),
                ('q1', 'd2', 2),
                ('q1', 'd4', 1),
                ('q2', 'd5', 1);
            """
        )
        rows = [
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d1", "rank": 1, "score": 1.0},
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d3", "rank": 2, "score": 0.5},
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d2", "rank": 3, "score": 0.4},
            {"arm": "a", "split": "dev", "query_id": "q1", "doc_id": "d4", "rank": 4, "score": 0.3},
            {"arm": "a", "split": "test", "query_id": "q2", "doc_id": "d6", "rank": 1, "score": 1.0},
            {"arm": "a", "split": "test", "query_id": "q2", "doc_id": "d5", "rank": 2, "score": 0.5},
            {"arm": "a", "split": "test", "query_id": "q3", "doc_id": "d7", "rank": 1, "score": 1.0},
        ]
        write_rankings(con, rows)
        found = {(row["split"], row["query_id"]): row for row in score_metrics(con, 4)}

        self.assertEqual(set(found), {("dev", "q1"), ("test", "q2")})
        q1 = found[("dev", "q1")]
        self.assertAlmostEqual(q1["ndcg"], 0.9304509197357168, places=12)
        self.assertAlmostEqual(q1["recall"], 1.0, places=12)
        self.assertAlmostEqual(q1["mrr"], 1.0, places=12)

        q2 = found[("test", "q2")]
        self.assertAlmostEqual(
            q2["ndcg"], ndcg_at_k(["d6", "d5"], {"d5": 1}, 4), places=12
        )
        self.assertAlmostEqual(q2["recall"], recall_at_k(["d6", "d5"], {"d5": 1}, 4), places=12)
        self.assertAlmostEqual(q2["mrr"], mrr_at_k(["d6", "d5"], {"d5": 1}, 4), places=12)
        self.assertAlmostEqual(q2["mrr"], 0.5, places=12)
        con.close()


if __name__ == "__main__":
    unittest.main()
