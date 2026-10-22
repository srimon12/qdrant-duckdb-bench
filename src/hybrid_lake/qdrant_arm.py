"""Qdrant 1.20 text-index BM25, over REST.

The Python client is not required. v1 talks to the server that just shipped
the `text` query, and the request bodies are the ones probed against 1.20.0.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from hybrid_lake.profile import COLLECTION, PROFILE


class QdrantError(RuntimeError):
    pass


class QdrantText:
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
                f"Qdrant at {self.base} is {version or 'unknown'}. v1 requires 1.20.x."
            )
        return version

    def recreate(self, docs: list[tuple[str, str]]) -> None:
        self._delete_collection()
        self._json(
            "PUT",
            f"/collections/{COLLECTION}",
            {
                "vectors": {"size": 4, "distance": "Cosine"},
                "shard_number": PROFILE["shard_number"],
                "hnsw_config": {"m": PROFILE["hnsw_m"]},
            },
        )
        self._json(
            "PUT",
            f"/collections/{COLLECTION}/index?wait=true",
            {
                "field_name": "text",
                "field_schema": {
                    "type": "text",
                    "tokenizer": PROFILE["qdrant_tokenizer"],
                    "lowercase": PROFILE["lowercase"],
                    "scoring": {"type": "bm25"},
                },
            },
        )
        points = []
        for index, (doc_id, text) in enumerate(docs, start=1):
            points.append(
                {
                    "id": index,
                    "vector": [1.0, 0.0, 0.0, 0.0],
                    "payload": {"doc_id": doc_id, "text": text},
                }
            )
        # Dummy vectors exist because a collection still wants a vector slot.
        # hnsw m=0 keeps this arm from building a graph we never search.
        # The same vector on every point must not be used as a ranker.
        self._json(
            "PUT",
            f"/collections/{COLLECTION}/points?wait=true",
            {"points": points},
        )

    def search(self, queries: list[tuple[str, str]]) -> tuple[list[dict], float]:
        rows: list[dict] = []
        started = time.perf_counter()
        for query_id, text in queries:
            body = self._json(
                "POST",
                f"/collections/{COLLECTION}/points/query",
                {
                    "query": {
                        "text": {
                            "query": text,
                            "scoring": {
                                "bm25": {
                                    "k": PROFILE["bm25_k"],
                                    "b": PROFILE["bm25_b"],
                                }
                            },
                        }
                    },
                    "using": "text",
                    "limit": PROFILE["cutoff"],
                    "with_payload": True,
                },
            )
            points = body.get("result", {}).get("points", [])
            for rank, point in enumerate(points, start=1):
                payload = point.get("payload") or {}
                rows.append(
                    {
                        "arm": "qdrant_text",
                        "query_id": query_id,
                        "doc_id": payload["doc_id"],
                        "rank": rank,
                        "score": float(point["score"]),
                    }
                )
        return rows, time.perf_counter() - started

    def _delete_collection(self) -> None:
        status, _ = self._raw("DELETE", f"/collections/{COLLECTION}", None, timeout=30)
        if status not in (200, 404):
            raise QdrantError(f"DELETE collection failed with HTTP {status}")

    def _json(self, method: str, path: str, body: dict | None = None, timeout: int = 120) -> dict:
        status, raw = self._raw(method, path, body, timeout)
        if status >= 400:
            raise QdrantError(f"{method} {path} -> {status}: {raw}")
        if not raw:
            return {}
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("status") == "error":
            raise QdrantError(f"{method} {path} -> {parsed}")
        return parsed

    def _raw(self, method: str, path: str, body: dict | None, timeout: int) -> tuple[int, str]:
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
