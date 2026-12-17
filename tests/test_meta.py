import unittest

from hybrid_lake.meta import ROOT, repo_path, versions_match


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


class VersionsMatchTests(unittest.TestCase):
    def test_same_versions_attach(self):
        payload = {"meta": {"versions": {"duckdb_python": "2.0.1", "qdrant": "1.20.4"}}}
        sidecar = {"versions": {"duckdb_python": "2.0.1", "qdrant": "1.20.4"}}
        self.assertTrue(versions_match(payload, sidecar))

    def test_missing_or_mismatched_versions_do_not_attach(self):
        payload = {"meta": {"versions": {"duckdb_python": "2.0.1", "qdrant": "1.20.4"}}}
        self.assertFalse(versions_match(payload, {}))
        self.assertFalse(
            versions_match(payload, {"versions": {"duckdb_python": "2.0.0", "qdrant": "1.20.2"}})
        )


if __name__ == "__main__":
    unittest.main()
