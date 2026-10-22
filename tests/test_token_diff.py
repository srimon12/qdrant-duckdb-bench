import unittest

from hybrid_lake.token_diff import compare, qdrant_tokens, sample_docs, summarize


class TokenDiffTests(unittest.TestCase):
    def test_qdrant_tokens_folds_accents_and_splits_punctuation(self):
        self.assertEqual(
            qdrant_tokens("Café, running_42! don't"),
            ["cafe", "running", "42", "don", "t"],
        )

    def test_compare_reports_both_sides(self):
        row = compare(["alpha", "beta"], ["alpha", "gamma"])
        self.assertFalse(row["exact"])
        self.assertAlmostEqual(row["jaccard"], 1 / 3)
        self.assertEqual(row["only_duckdb"], ["beta"])
        self.assertEqual(row["only_qdrant"], ["gamma"])
        self.assertEqual(row["duckdb_len"], 2)
        self.assertEqual(row["qdrant_len"], 2)

    def test_summarize_counts_exact_matches_and_examples(self):
        docs = [
            {"doc_id": "d1", "text": "alpha beta"},
            {"doc_id": "d2", "text": "gamma delta"},
            {"doc_id": "d3", "text": "epsilon"},
        ]
        summary = summarize(
            docs,
            aligned_tokens=qdrant_tokens,
            default_tokens=lambda text: qdrant_tokens(text)[:1],
            size=3,
        )
        self.assertEqual(summary["sample_size"], 3)
        self.assertEqual(summary["aligned"]["exact_match_rate"], 1.0)
        self.assertAlmostEqual(summary["default"]["exact_match_rate"], 1 / 3)
        self.assertLess(summary["default"]["mean_jaccard"], 1.0)
        self.assertTrue(summary["default"]["examples"])

    def test_sample_is_deterministic(self):
        docs = [{"doc_id": str(index), "text": "x"} for index in range(20)]
        first = [row["doc_id"] for row in sample_docs(docs, size=5, seed=7)]
        second = [row["doc_id"] for row in sample_docs(docs, size=5, seed=7)]
        self.assertEqual(first, second)
        self.assertEqual(len(first), 5)


if __name__ == "__main__":
    unittest.main()
