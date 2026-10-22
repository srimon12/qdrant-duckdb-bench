"""Corpus conversion, manifest, and query split tests."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from hybrid_lake.corpus import Source, convert_beir, download, load, split_queries

CORPUS = [
    {"_id": "d1", "title": "  Alpha  ", "text": "  first body  "},
    {"_id": "d2", "title": "", "text": "  second body  "},
    {"_id": "d3", "title": " Gamma ", "text": " third "},
]
QUERIES = [
    {"_id": "q1", "text": "alpha"},
    {"_id": "q2", "text": "beta"},
    {"_id": "q3", "text": "gamma"},
]
QRELS = [
    ("q1", "d1", 1),
    ("q1", "d2", 0),
    ("q2", "d3", 1),
    ("q_missing", "d1", 1),
    ("q1", "d_missing", 1),
]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def write_qrels(path: Path, rows: list[tuple[str, str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["query-id\tcorpus-id\tscore\n"]
    lines.extend(f"{query_id}\t{doc_id}\t{grade}\n" for query_id, doc_id, grade in rows)
    path.write_text("".join(lines), encoding="utf-8")


def build_beir(root: Path, qrels_name: str = "test.tsv") -> Path:
    write_jsonl(root / "corpus.jsonl", CORPUS)
    write_jsonl(root / "queries.jsonl", QUERIES)
    write_qrels(root / "qrels" / qrels_name, QRELS)
    return root


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class CorpusTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.raw = build_beir(self.root / "raw" / "tiny")
        self.out = self.root / "tiny"

    def test_converts_docs_queries_and_qrels(self) -> None:
        manifest = convert_beir(self.raw, self.out)

        docs = read_jsonl(self.out / "docs.jsonl")
        self.assertEqual([row["doc_id"] for row in docs], ["d1", "d2", "d3"])
        self.assertEqual(docs[0]["text"], "Alpha\nfirst body")
        self.assertEqual(docs[1]["text"], "second body")
        self.assertEqual(docs[2]["text"], "Gamma\nthird")

        self.assertEqual(
            read_jsonl(self.out / "queries.jsonl"),
            [
                {"query_id": "q1", "text": "alpha"},
                {"query_id": "q2", "text": "beta"},
                {"query_id": "q3", "text": "gamma"},
            ],
        )
        self.assertEqual(
            read_jsonl(self.out / "qrels.jsonl"),
            [
                {"query_id": "q1", "doc_id": "d1", "grade": 1},
                {"query_id": "q1", "doc_id": "d2", "grade": 0},
                {"query_id": "q2", "doc_id": "d3", "grade": 1},
            ],
        )
        self.assertEqual(
            manifest["counts"],
            {"docs": 3, "queries": 3, "qrels": 3, "judged_queries": 2},
        )
        self.assertEqual(manifest["dropped_qrels"], 2)
        self.assertEqual(manifest["dataset"], "tiny")
        self.assertIsNone(manifest["source_url"])
        self.assertIsNone(manifest["zip_sha256"])
        self.assertRegex(manifest["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_second_conversion_is_byte_identical(self) -> None:
        convert_beir(self.raw, self.out)
        names = ("docs.jsonl", "queries.jsonl", "qrels.jsonl")
        first = {name: (self.out / name).read_bytes() for name in names}

        convert_beir(self.raw, self.out)

        self.assertEqual({name: (self.out / name).read_bytes() for name in names}, first)

    def test_split_is_stable_disjoint_and_exhaustive(self) -> None:
        convert_beir(self.raw, self.out)
        corpus = load("tiny", root=self.root)

        split = split_queries(corpus)
        self.assertEqual(split, split_queries(corpus))
        self.assertEqual(split["dev"], sorted(split["dev"]))
        self.assertEqual(split["test"], sorted(split["test"]))
        dev, test = set(split["dev"]), set(split["test"])
        self.assertFalse(dev & test)
        self.assertEqual(dev | test, {"q1", "q2"})

        self.assertEqual(split_queries(corpus, 0.0), {"dev": [], "test": ["q1", "q2"]})
        self.assertEqual(split_queries(corpus, 1.0), {"dev": ["q1", "q2"], "test": []})

    def test_load_returns_corpus(self) -> None:
        convert_beir(self.raw, self.out)

        corpus = load("tiny", root=self.root)

        self.assertEqual(corpus.name, "tiny")
        self.assertEqual(len(corpus.docs), 3)
        self.assertEqual(len(corpus.queries), 3)
        self.assertEqual(len(corpus.qrels), 3)
        self.assertEqual(corpus.manifest["dataset"], "tiny")

    def test_load_missing_corpus_names_the_command(self) -> None:
        with self.assertRaises(FileNotFoundError) as caught:
            load("absent", root=self.root)

        self.assertIn(
            "PYTHONPATH=src .venv/bin/python data/download.py absent",
            str(caught.exception),
        )

    def test_dev_qrels_used_when_test_is_absent(self) -> None:
        raw = build_beir(self.root / "raw" / "tiny", qrels_name="dev.tsv")

        manifest = convert_beir(raw, self.out)

        self.assertEqual(manifest["counts"]["qrels"], 3)
        self.assertEqual(manifest["dropped_qrels"], 2)

    def test_download_records_the_checksum_it_fetched(self) -> None:
        archive = self.root / "tiny.zip"
        with zipfile.ZipFile(archive, "w") as zip_file:
            for name in ("corpus.jsonl", "queries.jsonl", "qrels/test.tsv"):
                zip_file.write(self.raw / name, arcname=f"tiny/{name}")
        expected = hashlib.sha256(archive.read_bytes()).hexdigest()
        source = Source(url=archive.as_uri(), sha256=None)

        with mock.patch.dict("hybrid_lake.corpus.DATASETS", {"tiny": source}):
            out = download("tiny", root=self.root / "data")

        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["zip_sha256"], expected)
        self.assertEqual(manifest["source_url"], archive.as_uri())
        self.assertEqual(manifest["counts"]["qrels"], 3)


if __name__ == "__main__":
    unittest.main()
