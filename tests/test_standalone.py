import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _env_without_extension():
    env = os.environ.copy()
    for key in ("QDRANT_EXTENSION", "QDRANT_EXTENSION_REPO", "QDRANT_GRPC_URL"):
        env.pop(key, None)
    env["PYTHONPATH"] = str(SRC)
    return env


class StandaloneCoreTests(unittest.TestCase):
    def test_core_imports_skip_extension_module_and_env_does_not_opt_in(self):
        env = _env_without_extension()
        env["QDRANT_EXTENSION"] = str(ROOT.parent / "missing" / "qdrant.duckdb_extension")
        env["QDRANT_EXTENSION_REPO"] = str(ROOT.parent / "missing-extension-repo")
        env["QDRANT_GRPC_URL"] = "http://127.0.0.1:1"
        code = """
import sys
from hybrid_lake import bench, fiqa, qdrant_bench, scaling, tenants
assert "hybrid_lake.ext_arm" not in sys.modules
args = fiqa.parse_args([])
assert args.extension is None
assert args.extension_repo is None
assert args.ext_grpc_url == "http://127.0.0.1:6338"
explicit = fiqa.parse_args(["--extension", "custom.duckdb_extension"])
assert explicit.extension == "custom.duckdb_extension"
assert "hybrid_lake.ext_arm" not in sys.modules
print("ok")
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_extension_module_loads_only_when_extension_path_supplied(self):
        env = _env_without_extension()
        code = """
import sys
from hybrid_lake import fiqa
kwargs = dict(
    extension_repo=None,
    split_ids={"dev": [], "test": []},
    query_by_id={},
    query_vector={},
    rankings=[],
    judge=None,
    configs={},
)
result = fiqa._run_extension(None, None, None, "http://127.0.0.1:1", **kwargs)
assert result["status"] == "skipped"
assert "hybrid_lake.ext_arm" not in sys.modules
result = fiqa._run_extension(None, None, "missing.duckdb_extension", "http://127.0.0.1:1", **kwargs)
assert result["status"] == "blocked"
assert "hybrid_lake.ext_arm" in sys.modules
print("ok")
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_verify_results_passes_without_extension_env(self):
        env = _env_without_extension()
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "verify_results.py")],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK arms=", result.stdout)
        self.assertNotIn("extension", result.stderr.lower())

    def test_core_verify_never_loads_extension_binary(self):
        source = (ROOT / "scripts" / "verify_results.py").read_text()
        self.assertNotIn("allow_unsigned_extensions", source)
        self.assertNotIn("duckdb_extensions", source)
        self.assertNotIn("LOAD '", source)
        env = _env_without_extension()
        code = """
import duckdb
import runpy

original = duckdb.connect

class Guarded:
    def __init__(self, con):
        self._con = con

    def execute(self, sql, *args, **kwargs):
        upper = sql.upper()
        if "LOAD " in upper or "DUCKDB_EXTENSIONS" in upper:
            raise AssertionError(f"verify attempted extension SQL: {sql}")
        return self._con.execute(sql, *args, **kwargs)

    def close(self):
        return self._con.close()

def guarded(*args, **kwargs):
    config = kwargs.get("config") or {}
    if config.get("allow_unsigned_extensions") in ("true", True, 1, "1"):
        raise AssertionError("verify attempted unsigned extension load")
    return Guarded(original(*args, **kwargs))

duckdb.connect = guarded
runpy.run_path("scripts/verify_results.py", run_name="__main__")
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK arms=", result.stdout)

    def test_makefile_has_no_sibling_repo_defaults_or_core_extension_args(self):
        text = (ROOT / "Makefile").read_text()
        self.assertNotIn("duckdb-qdrant-extension", text)
        for name in ("QDRANT_EXTENSION", "QDRANT_EXTENSION_REPO"):
            for line in text.splitlines():
                if line.startswith(name + " ?="):
                    self.assertEqual(line.split("?=", 1)[1].strip(), "")
        blocks = {}
        current = None
        for line in text.splitlines():
            if line and not line.startswith((" ", "\t")) and ":" in line and not line.startswith((".PHONY", "ifeq", "else", "endif")):
                current = line.split(":", 1)[0].strip()
                blocks[current] = []
            elif current:
                blocks[current].append(line)
        for target in ("bench", "fiqa", "fiqa-smoke", "scaling", "tenants", "qdrant-probes", "verify", "test"):
            recipe = "\n".join(blocks.get(target, []))
            self.assertNotIn("--extension", recipe)
            self.assertNotIn("QDRANT_EXTENSION", recipe)
            self.assertNotIn("QDRANT_GRPC_URL", recipe)


if __name__ == "__main__":
    unittest.main()
