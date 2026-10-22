import unittest
from pathlib import Path

from hybrid_lake.duck_arm import build_fts, connect, load_jsonl, search_fts

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "data" / "fixture"


class FtsTests(unittest.TestCase):
    def test_alpha_beta_prefers_the_shorter_match_and_drops_d4(self):
        con = connect()
        load_jsonl(con, "docs", FIXTURE / "docs.jsonl", "{doc_id: 'VARCHAR', text: 'VARCHAR'}")
        build_fts(con)
        rows, _elapsed = search_fts(con, [("q_alpha_beta", "alpha beta")])
        order = [row["doc_id"] for row in rows]
        self.assertIn("d1", order)
        self.assertIn("d2", order)
        self.assertLess(order.index("d2"), order.index("d1"))
        self.assertNotIn("d4", order)
        con.close()
