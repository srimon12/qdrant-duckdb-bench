"""Qdrant 1.20 over REST.

One class owns collection lifecycle, ingest, and every query shape the bench
uses: text BM25, sparse BM25, dense, and RRF/DBSF fusion. The Python client is
not a dependency; the request bodies are the ones probed against 1.20.0.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from hybrid_lake.profile import PROFILE


class QdrantError(RuntimeError):
    pass


class QdrantStore:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")

    def ready(self) -> bool:
        try:
            status, _ = self._raw("GET", "/readyz", None, timeout=2)
        except QdrantError:
            return False
        return status == 200

    def version(self) -> str:
        body = self._json("GET", "/")
        version = str(body.get("version", ""))
        if not version.startswith("1.20."):
            raise QdrantError(
                f"Qdrant at {self.base} is {version or 'unknown'}. This bench requires 1.20.x."
            )
        return version

    def commit(self) -> str:
        return str(self._json("GET", "/").get("commit", ""))

    def create_collection(
        self,
        name: str,
        *,
        dense_dim: int | None,
        hnsw_m: int,
        hnsw_ef_construct: int = 100,
        sparse_vectors: list[str] | None = None,
        shard_number: int = 1,
        datatype: str | None = None,
        default_segment_number: int | None = None,
        indexing_threshold: int | None = None,
    ) -> float:
        started = time.perf_counter()
        self._delete_collection(name)
        body: dict = {"shard_number": shard_number}
        if dense_dim is not None:
            vector: dict = {"size": dense_dim, "distance": "Cosine"}
            if datatype:
                vector["datatype"] = datatype
            body["vectors"] = {"dense": vector}
            body["hnsw_config"] = {"m": hnsw_m, "ef_construct": hnsw_ef_construct}
        if sparse_vectors:
            body["sparse_vectors"] = {vector: {"modifier": "idf"} for vector in sparse_vectors}
        optimizer: dict = {}
        if default_segment_number is not None:
            optimizer["default_segment_number"] = default_segment_number
        if indexing_threshold is not None:
            optimizer["indexing_threshold"] = indexing_threshold
        if optimizer:
            body["optimizers_config"] = optimizer
        self._json("PUT", f"/collections/{name}", body)
        return time.perf_counter() - started

    def create_collection_raw(self, name: str, body: dict) -> float:
        started = time.perf_counter()
        self._delete_collection(name)
        self._json("PUT", f"/collections/{name}", body)
        return time.perf_counter() - started

    def patch_collection(self, name: str, body: dict) -> float:
        started = time.perf_counter()
        self._json("PATCH", f"/collections/{name}", body, timeout=300)
        return time.perf_counter() - started

    def wait_segments(self, name: str, target: int = 1, timeout: float = 900.0) -> float:
        started = time.perf_counter()
        deadline = started + timeout
        while time.perf_counter() < deadline:
            result = self._json("GET", f"/collections/{name}").get("result", {})
            if int(result.get("segments_count") or 0) == target:
                return time.perf_counter() - started
            time.sleep(0.25)
        raise QdrantError(f"Collection {name} did not reach {target} segment(s)")

    def query_batch(self, name: str, searches: list[dict]) -> tuple[list[dict], float]:
        started = time.perf_counter()
        body = self._json(
            "POST",
            f"/collections/{name}/points/query/batch",
            {"searches": searches},
            timeout=300,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        return body.get("result", []), elapsed_ms

    def create_text_index(
        self,
        name: str,
        profile: dict,
        field: str = "text",
    ) -> float:
        started = time.perf_counter()
        schema: dict = {
            "type": "text",
            "tokenizer": profile["tokenizer"],
            "lowercase": profile["lowercase"],
            "scoring": {"type": "bm25"},
        }
        if profile.get("ascii_folding"):
            schema["ascii_folding"] = True
        if profile.get("stemmer"):
            schema["stemmer"] = profile["stemmer"]
        if profile.get("stopwords"):
            schema["stopwords"] = profile["stopwords"]
        self._json(
            "PUT",
            f"/collections/{name}/index?wait=true",
            {"field_name": field, "field_schema": schema},
            timeout=300,
        )
        return time.perf_counter() - started

    def create_keyword_index(
        self,
        name: str,
        field: str,
        *,
        is_tenant: bool = False,
    ) -> float:
        schema: dict = {"type": "keyword"}
        if is_tenant:
            schema["is_tenant"] = True
        return self.create_payload_index(name, field, schema)

    def create_payload_index(self, name: str, field: str, schema: dict) -> float:
        started = time.perf_counter()
        self._json(
            "PUT",
            f"/collections/{name}/index?wait=true",
            {"field_name": field, "field_schema": schema},
            timeout=300,
        )
        return time.perf_counter() - started

    def upsert(self, name: str, points: list[dict], batch_size: int = 256) -> float:
        started = time.perf_counter()
        for start in range(0, len(points), batch_size):
            batch = points[start : start + batch_size]
            self._json(
                "PUT",
                f"/collections/{name}/points?wait=true",
                {"points": batch},
                timeout=300,
            )
        return time.perf_counter() - started

    def wait_green(self, name: str, timeout: float = 900.0) -> float:
        started = time.perf_counter()
        deadline = started + timeout
        while time.perf_counter() < deadline:
            body = self._json("GET", f"/collections/{name}")
            result = body.get("result", {})
            optimizer = result.get("optimizer_status")
            optimizer_ok = optimizer == "ok" or (
                isinstance(optimizer, dict) and "ok" in optimizer
            )
            if result.get("status") == "green" and optimizer_ok:
                return time.perf_counter() - started
            time.sleep(0.25)
        raise QdrantError(f"Collection {name} did not reach green within {timeout:.0f}s")

    def wait_indexed(
        self,
        name: str,
        timeout: float = 900.0,
        target: int | None = None,
    ) -> float:
        """Wait for a settled vector index.

        `indexed_vectors_count` mixes dense and sparse slots, so it is only a
        lower bound. Green status plus an ok optimizer is the completion gate.
        The REST shape cannot prove each dense slot is indexed separately; a
        collection that reports green with a half-built dense graph would pass.
        The count target is an explicit caller value, else the point count.
        """
        started = time.perf_counter()
        deadline = started + timeout
        points = 0
        indexed = 0
        status = None
        optimizer = None
        while time.perf_counter() < deadline:
            result = self._json("GET", f"/collections/{name}").get("result", {})
            points = int(result.get("points_count") or 0)
            indexed = int(result.get("indexed_vectors_count") or 0)
            status = result.get("status")
            optimizer = result.get("optimizer_status")
            optimizer_ok = optimizer == "ok" or (
                isinstance(optimizer, dict) and "ok" in optimizer
            )
            wanted = target if target is not None else points
            if status == "green" and optimizer_ok and wanted and indexed >= wanted:
                return time.perf_counter() - started
            time.sleep(0.25)
        raise QdrantError(
            f"Collection {name} not settled: status={status} optimizer={optimizer} "
            f"indexed={indexed} points={points} target={target or points} "
            f"within {timeout:.0f}s"
        )

    def delete_collection(self, name: str) -> None:
        self._delete_collection(name)

    def stats(self, name: str) -> dict:
        body = self._json("GET", f"/collections/{name}")
        return body.get("result", {})

    def telemetry(self, details_level: int = 1) -> dict:
        return self._json("GET", f"/telemetry?details_level={details_level}", timeout=120)

    def request_counts(self) -> dict:
        body = self.telemetry(details_level=3)
        return (body.get("result") or {}).get("requests") or {}

    def delete_points(self, name: str, ids: list[int]) -> float:
        started = time.perf_counter()
        self._json(
            "POST",
            f"/collections/{name}/points/delete?wait=true",
            {"points": ids},
            timeout=300,
        )
        return time.perf_counter() - started

    def disk_bytes(self, name: str, container: str = "hybrid-lake-qdrant") -> int | None:
        path = f"/qdrant/storage/collections/{name}"
        try:
            out = subprocess.run(
                ["docker", "exec", container, "du", "-s", "--block-size=1", path],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        field = out.stdout.strip().split()
        return int(field[0]) if field else None

    def snapshot_bytes(self, name: str) -> int | None:
        try:
            body = self._json("POST", f"/collections/{name}/snapshots", timeout=300)
            snapshot = body.get("result", {})
            size = snapshot.get("size")
            snapshot_name = snapshot.get("name")
            if snapshot_name:
                quoted = urllib.parse.quote(snapshot_name, safe="")
                self._raw(
                    "DELETE",
                    f"/collections/{name}/snapshots/{quoted}",
                    None,
                    timeout=60,
                )
            return int(size) if size is not None else None
        except QdrantError:
            return None

    def query(self, name: str, body: dict) -> tuple[list[dict], float]:
        started = time.perf_counter()
        response = self._json(
            "POST",
            f"/collections/{name}/points/query",
            body,
            timeout=300,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        return response.get("result", {}).get("points", []), elapsed_ms

    def search_text(
        self,
        name: str,
        field: str,
        text: str,
        limit: int,
        k: float,
        b: float,
    ) -> tuple[list[dict], float]:
        return self.query(
            name,
            {
                "query": {
                    "text": {
                        "query": text,
                        "scoring": {"bm25": {"k": k, "b": b}},
                    }
                },
                "using": field,
                "limit": limit,
                "with_payload": True,
            },
        )

    def search_dense(
        self,
        name: str,
        vector_name: str,
        vector: list[float],
        limit: int,
        hnsw_ef: int,
    ) -> tuple[list[dict], float]:
        return self.query(
            name,
            {
                "query": vector,
                "using": vector_name,
                "limit": limit,
                "with_payload": True,
                "params": {"hnsw_ef": hnsw_ef},
            },
        )

    def search_sparse(
        self,
        name: str,
        vector_name: str,
        text: str,
        limit: int,
        options: dict | None,
    ) -> tuple[list[dict], float]:
        query: dict = {"text": text, "model": "qdrant/bm25"}
        if options:
            query["options"] = options
        return self.query(
            name,
            {
                "query": query,
                "using": vector_name,
                "limit": limit,
                "with_payload": True,
            },
        )

    def search_fusion(
        self,
        name: str,
        prefetches: list[dict],
        fusion: dict,
        limit: int,
    ) -> tuple[list[dict], float]:
        return self.query(
            name,
            {
                "prefetch": prefetches,
                "query": fusion,
                "limit": limit,
                "with_payload": True,
            },
        )

    def _delete_collection(self, name: str) -> None:
        status, _ = self._raw("DELETE", f"/collections/{name}", None, timeout=60)
        if status not in (200, 404):
            raise QdrantError(f"DELETE collection {name} failed with HTTP {status}")

    def _json(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        timeout: int = 120,
    ) -> dict:
        status, raw = self._raw(method, path, body, timeout)
        if status >= 400:
            raise QdrantError(f"{method} {path} -> {status}: {raw}")
        if not raw:
            return {}
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("status") == "error":
            raise QdrantError(f"{method} {path} -> {parsed}")
        return parsed

    def _raw(
        self,
        method: str,
        path: str,
        body: dict | None,
        timeout: int,
    ) -> tuple[int, str]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode()
            if exc.code == 404 and method == "DELETE":
                return 404, detail
            raise QdrantError(f"{method} {path} -> {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise QdrantError(
                f"Cannot reach Qdrant at {self.base} ({exc.reason}). Start it with `make up`."
            ) from exc


def fixture_points(docs: list[tuple[str, str]]) -> list[dict]:
    return [
        {
            "id": index,
            "vector": {"dense": [1.0, 0.0, 0.0, 0.0]},
            "payload": {"doc_id": doc_id, "text": text},
        }
        for index, (doc_id, text) in enumerate(docs, start=1)
    ]


def fixture_store(url: str) -> QdrantStore:
    store = QdrantStore(url)
    if not store.ready():
        raise QdrantError(f"Qdrant is not ready at {url}. Run `make up` and retry.")
    return store


def fixture_profile_text() -> dict:
    return {
        "tokenizer": PROFILE["qdrant_tokenizer"],
        "lowercase": PROFILE["lowercase"],
        "ascii_folding": False,
    }


def request_delta(before: dict, after: dict, *, protocol: str, match: str) -> dict:
    """Count server-reported requests in one endpoint family between snapshots."""
    def total(snapshot: dict) -> int:
        endpoints = (snapshot.get(protocol) or {}).get("responses") or {}
        found = 0
        for endpoint, statuses in endpoints.items():
            if not endpoint.endswith(match):
                continue
            for status, value in (statuses or {}).items():
                ok = (protocol == "grpc" and str(status) == "0") or (
                    protocol != "grpc" and str(status).startswith("2")
                )
                if ok:
                    found += int((value or {}).get("count") or 0)
        return found

    return {
        "protocol": protocol,
        "match": match,
        "before": total(before),
        "after": total(after),
        "delta": total(after) - total(before),
    }
