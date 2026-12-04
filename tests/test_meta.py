import unittest

from hybrid_lake.meta import ROOT, repo_path


class RepoPathTests(unittest.TestCase):
    def test_path_inside_repo_is_relative_to_the_repo(self):
        self.assertEqual(
            repo_path(ROOT / "results" / "fiqa-report.md"), "results/fiqa-report.md"
        )

    def test_path_outside_repo_keeps_the_file_name_only(self):
        recorded = repo_path(ROOT.parent / "duckdb-qdrant-extension" / "qdrant.duckdb_extension")
        self.assertEqual(
            recorded, "../duckdb-qdrant-extension/qdrant.duckdb_extension"
        )
        self.assertNotIn("\\", recorded)


if __name__ == "__main__":
    unittest.main()
