"""Download BEIR datasets and convert them to the bench jsonl layout."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Source:
    url: str
    sha256: str | None


DATASETS: dict[str, Source] = {
    "fiqa": Source(
        url="https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip",
        sha256="32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02",
    ),
    "scifact": Source(
        url="https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip",
        sha256=None,
    ),
}


@dataclass
class Corpus:
    name: str
    docs: list[dict]
    queries: list[dict]
    qrels: list[dict]
    manifest: dict


def download(name: str, root: Path = ROOT / "data", force: bool = False) -> Path:
    source = DATASETS[name]
    raw_root = Path(root) / "raw"
    raw_root.mkdir(parents=True, exist_ok=True)
    zip_path = raw_root / f"{name}.zip"
    raw_dir = raw_root / name
    out_dir = Path(root) / name

    if force or not zip_path.exists() or _checksum_mismatch(zip_path, source.sha256):
        _fetch(source.url, zip_path)
    checksum = _sha256(zip_path)
    if source.sha256 is not None and checksum != source.sha256:
        raise ValueError(f"{zip_path} does not match the pinned sha256 for {name}")

    if force or not _is_beir(raw_dir):
        _extract(zip_path, raw_dir)

    convert_beir(raw_dir, out_dir, replace(source, sha256=checksum))
    return out_dir


def convert_beir(raw_dir: Path, out_dir: Path, source: Source | None = None) -> dict:
    raw_dir = Path(raw_dir)
    out_dir = Path(out_dir)
    docs = _read_jsonl(raw_dir / "corpus.jsonl")
    queries = _read_jsonl(raw_dir / "queries.jsonl")
    doc_ids = {str(row["_id"]) for row in docs}
    query_ids = {str(row["_id"]) for row in queries}

    qrels_path = _qrels_path(raw_dir)
    if qrels_path is None:
        raise FileNotFoundError(f"{raw_dir} has neither qrels/test.tsv nor qrels/dev.tsv")

    grades: dict[tuple[str, str], int] = {}
    dropped = 0
    with qrels_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            query_id = str(row["query-id"])
            doc_id = str(row["corpus-id"])
            if query_id not in query_ids or doc_id not in doc_ids:
                dropped += 1
                continue
            grades[(query_id, doc_id)] = int(row["score"])

    doc_rows = [{"doc_id": str(row["_id"]), "text": _doc_text(row)} for row in docs]
    query_rows = [{"query_id": str(row["_id"]), "text": row["text"]} for row in queries]
    qrel_rows = [
        {"query_id": query_id, "doc_id": doc_id, "grade": grade}
        for (query_id, doc_id), grade in sorted(grades.items())
    ]

    manifest = {
        "dataset": raw_dir.name,
        "source_url": source.url if source else None,
        "zip_sha256": source.sha256 if source else None,
        "counts": {
            "docs": len(doc_rows),
            "queries": len(query_rows),
            "qrels": len(qrel_rows),
            "judged_queries": len({row["query_id"] for row in qrel_rows}),
        },
        "dropped_qrels": dropped,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    _write_jsonl(out_dir / "docs.jsonl", doc_rows)
    _write_jsonl(out_dir / "queries.jsonl", query_rows)
    _write_jsonl(out_dir / "qrels.jsonl", qrel_rows)
    _write_json(out_dir / "manifest.json", manifest)
    return manifest


def load(name: str, root: Path = ROOT / "data") -> Corpus:
    out_dir = Path(root) / name
    filenames = ("manifest.json", "docs.jsonl", "queries.jsonl", "qrels.jsonl")
    if not all((out_dir / filename).is_file() for filename in filenames):
        raise FileNotFoundError(
            f"corpus {name!r} is not built at {out_dir}. "
            f"Run: PYTHONPATH=src .venv/bin/python data/download.py {name}"
        )
    return Corpus(
        name=name,
        docs=_read_jsonl(out_dir / "docs.jsonl"),
        queries=_read_jsonl(out_dir / "queries.jsonl"),
        qrels=_read_jsonl(out_dir / "qrels.jsonl"),
        manifest=json.loads((out_dir / "manifest.json").read_text(encoding="utf-8")),
    )


def split_queries(corpus: Corpus, dev_fraction: float = 0.3) -> dict[str, list[str]]:
    if not 0.0 <= dev_fraction <= 1.0:
        raise ValueError(f"dev_fraction must be in [0, 1], got {dev_fraction}")
    cutoff = int(dev_fraction * 10000)
    eligible = sorted({row["query_id"] for row in corpus.qrels if row["grade"] > 0})
    dev = [query_id for query_id in eligible if _bucket(query_id) < cutoff]
    test = [query_id for query_id in eligible if _bucket(query_id) >= cutoff]
    return {"dev": dev, "test": test}


def _doc_text(row: dict) -> str:
    title = (row.get("title") or "").strip()
    text = (row.get("text") or "").strip()
    if not title:
        return text
    return f"{title}\n{text}" if text else title


def _bucket(query_id: str) -> int:
    digest = hashlib.sha256(query_id.encode()).digest()[:8]
    return int.from_bytes(digest, "big") % 10000


def _qrels_path(raw_dir: Path) -> Path | None:
    for name in ("test.tsv", "dev.tsv"):
        path = raw_dir / "qrels" / name
        if path.is_file():
            return path
    return None


def _is_beir(raw_dir: Path) -> bool:
    return (
        (raw_dir / "corpus.jsonl").is_file()
        and (raw_dir / "queries.jsonl").is_file()
        and _qrels_path(raw_dir) is not None
    )


def _fetch(url: str, path: Path) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle, urllib.request.urlopen(url, timeout=120) as response:
            shutil.copyfileobj(response, handle)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _extract(zip_path: Path, raw_dir: Path) -> None:
    staging = Path(tempfile.mkdtemp(dir=raw_dir.parent, prefix=f".{raw_dir.name}-"))
    try:
        with zipfile.ZipFile(zip_path) as archive:
            root = staging.resolve()
            for member in archive.infolist():
                if not (staging / member.filename).resolve().is_relative_to(root):
                    raise ValueError(f"{zip_path} member {member.filename!r} escapes {staging}")
            archive.extractall(staging)
        entries = list(staging.iterdir())
        payload = entries[0] if len(entries) == 1 and entries[0].is_dir() else staging
        if raw_dir.exists():
            shutil.rmtree(raw_dir)
        shutil.move(str(payload), str(raw_dir))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _checksum_mismatch(path: Path, expected: str | None) -> bool:
    return expected is not None and _sha256(path) != expected


def _read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    lines = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)
    _write_atomic(path, lines)


def _write_json(path: Path, payload: dict) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    _write_atomic(path, [text])


def _write_atomic(path: Path, chunks: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            for chunk in chunks:
                handle.write(chunk)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
