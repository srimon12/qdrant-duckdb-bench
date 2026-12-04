import unittest

import duckdb


def _fuse(con, fts_rows: list[tuple[str, int]], qdrant_rows: list[tuple[str, int]]):
    con.execute("CREATE OR REPLACE TEMP TABLE fts (doc_id VARCHAR, rank INTEGER)")
    con.execute("CREATE OR REPLACE TEMP TABLE qd (doc_id VARCHAR, rank INTEGER)")
    if fts_rows:
        con.executemany("INSERT INTO fts VALUES (?, ?)", fts_rows)
    if qdrant_rows:
        con.executemany("INSERT INTO qd VALUES (?, ?)", qdrant_rows)
    return con.execute(
        """
        SELECT
            COALESCE(f.doc_id, q.doc_id) AS doc_id,
            COALESCE(1.0 / (2 + f.rank), 0.0)
                + COALESCE(1.0 / (2 + q.rank), 0.0) AS score
        FROM fts AS f
        FULL OUTER JOIN qd AS q USING (doc_id)
        ORDER BY score DESC, doc_id
        """
    ).fetchall()


class CrossEngineRrfTests(unittest.TestCase):
    def setUp(self):
        self.con = duckdb.connect()

    def tearDown(self):
        self.con.close()

    def test_both_legs_contribute(self):
        found = _fuse(self.con, [("a", 1)], [("a", 1)])
        self.assertEqual(found, [("a", 1.0 / 3 + 1.0 / 3)])

    def test_fts_leg_empty_keeps_qdrant_row(self):
        found = _fuse(self.con, [], [("b", 1)])
        self.assertEqual(found, [("b", 1.0 / 3)])

    def test_qdrant_leg_empty_keeps_fts_row(self):
        found = _fuse(self.con, [("a", 2)], [])
        self.assertEqual(found, [("a", 1.0 / 4)])

    def test_both_legs_empty_returns_nothing(self):
        self.assertEqual(_fuse(self.con, [], []), [])


if __name__ == "__main__":
    unittest.main()
