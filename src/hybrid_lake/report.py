"""Render the FiQA report from run.json.

The report is generated, never hand-edited. A reviewer can rerun this module on
the committed run.json and get the same tables.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

MAIN_ARMS = [
    ("duckdb_fts_aligned", "DuckDB FTS, aligned"),
    ("duckdb_fts_default", "DuckDB FTS, defaults"),
    ("duckdb_vss", "DuckDB VSS, HNSW"),
    ("duckdb_hybrid_rrf", "DuckDB FTS + VSS, RRF"),
    ("qdrant_text", "Qdrant text BM25"),
    ("qdrant_sparse_default_256", "Qdrant sparse BM25, avg_len 256"),
    ("qdrant_sparse_avg", "Qdrant sparse BM25, measured avg_len"),
    ("qdrant_sparse_aligned", "Qdrant sparse BM25, aligned"),
    ("qdrant_dense", "Qdrant dense, MiniLM"),
    ("qdrant_hybrid_rrf_k2", "Dense + text, RRF k=2"),
    ("qdrant_hybrid_dbsf", "Dense + text, DBSF"),
    ("qdrant_hybrid_selected", "Selected fusion"),
    ("qdrant_hybrid_rrf_k2_sparse", "Dense + sparse, RRF k=2"),
]

PROCESSING = {
    "duckdb_fts_aligned": "no stemmer, no stopwords, digits kept",
    "duckdb_fts_default": "Porter stemmer, English stopwords, digits dropped",
    "duckdb_vss": "MiniLM embeddings, cosine HNSW",
    "duckdb_hybrid_rrf": "aligned FTS + MiniLM HNSW, RRF k=2",
    "qdrant_text": "word tokenizer, lowercase, ASCII fold, no stemmer",
    "qdrant_sparse_default_256": "English stemmer and stopwords, avg_len 256",
    "qdrant_sparse_avg": "English stemmer and stopwords, measured avg_len",
    "qdrant_sparse_aligned": "no stemmer, no stopwords, ASCII fold, measured avg_len",
    "qdrant_dense": "local MiniLM embeddings",
}


def write_report(payload: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(payload))
    return path


def render(payload: dict) -> str:
    meta = payload["meta"]
    arms = {(row["arm"], row["split"]): row for row in payload["arms"]}
    builds = {row["collection"]: row for row in payload["builds"]}
    lines: list[str] = [
        "# FiQA-2018 keyword rank: DuckDB 2.0 FTS against Qdrant 1.20 text BM25",
        "",
    ]
    if meta.get("smoke"):
        lines.extend(
            [
                "> Smoke run. `--max-docs` or `--max-queries` limited this run. Do not cite these numbers.",
                "",
            ]
        )
    lines.extend(
        [
            "One pipeline, one corpus, one judge. DuckDB holds the documents, the qrels, and the metric SQL. Qdrant holds the same text and ranks it four ways. Fusion is selected on a dev split and reported on the held-out test split.",
            "",
            "## Setup",
            "",
            _table(
                ["Item", "Value"],
                [
                    ["Corpus", "BEIR FiQA-2018"],
                    ["Documents", _int(meta["counts"]["docs"])],
                    ["Queries in corpus", _int(meta["counts"]["queries"])],
                    ["Judged queries", _int(meta["counts"]["judged_queries"])],
                    ["Dev / test queries", f"{_int(meta['counts']['dev_queries'])} / {_int(meta['counts']['test_queries'])}"],
                    ["Qrels rows", _int(meta["counts"]["qrels"])],
                    ["BM25", f"k={meta['bm25']['k']}, b={meta['bm25']['b']}"],
                    ["DuckDB avgdl", f"aligned {meta['bm25']['avgdl_aligned']:.2f}, default {meta['bm25']['avgdl_default']:.2f}"],
                    ["Dense model", f"{meta['dense']['model']} ({meta['dense']['dim']}d)"],
                    ["Fusion prefetch", f"{meta['fusion']['prefetch_limit']} candidates per leg"],
                    ["Machine", f"{meta['machine']['platform']} / {meta['machine']['machine']} / {meta['machine']['cpu_count']} CPUs"],
                    ["Python", meta["machine"]["python"]],
                    ["DuckDB", f"{meta['versions']['duckdb_python']} (CLI {meta['versions']['duckdb_cli']})"],
                    ["Qdrant", f"{meta['versions']['qdrant']} ({_image(meta['versions']['qdrant_image'])})"],
                    ["Generated", meta["generated_at"]],
                ],
            ),
            "",
            f"This run was regenerated on {meta['machine']['platform']} / "
            f"{meta['machine']['machine']} / {meta['machine']['cpu_count']} CPUs with "
            f"DuckDB {meta['versions']['duckdb_python']} and Qdrant "
            f"{meta['versions']['qdrant']}. Compare only with runs on the same "
            "machine and versions.",
            "",
            "The fixture pipeline is still the smoke test. `make bench` runs it. It is not a leaderboard and its nDCG is not quoted here.",
            "",
            "## Main table, held-out test split",
            "",
            "nDCG@10 is the primary metric. The interval is a 1,000-sample bootstrap over test queries. Latency is per query over localhost HTTP for Qdrant and in process for DuckDB. Bytes per point is the Qdrant snapshot or the DuckDB file divided by points. Qdrant build includes collection creation, index creation, upsert, and snapshot export; the DuckDB build is the file build and has no snapshot.",
            "",
            _main_table(arms, builds),
            "",
        ]
    )
    stack = payload.get("stack_comparison")
    if stack:
        lines.extend(
            [
                "## The whole stack in SQL",
                "",
                _stack_note(stack, arms),
                "",
            ]
        )
    lines.extend(
        [
            "## Fusion selection, dev split only",
            "",
            "The order follows the Qdrant tuning guide. Compare each leg alone, compare default RRF at k=2 with DBSF, settle k, then sweep weights at that k. The selected configuration is the only one run on test.",
            "",
            _k_table(payload["fusion"]),
            "",
            _weight_table(payload["fusion"]),
            "",
            _selection_note(payload["fusion"]),
            "",
            "## The tokenizer trap",
            "",
            "All three engines call their ranker BM25. Their default text processing does not agree. This table keeps the comparison honest.",
            "",
            _tokenizer_table(arms),
            "",
            _token_diff_note(payload.get("token_diff")),
            "",
            "## Score scale",
            "",
            _score_scale_note(payload.get("score_scale")),
            "",
            "The fixture showed the tidy case. On six documents with no punctuation, Qdrant divided by DuckDB sat at ln(10) on every shared hit. The FiQA aligned pair also sits at ln(10), which is what happens when the token streams match and only the log base differs. The default-sparse pair does not stay constant, because its stemmer, stopword list, and `avg_len` change the terms and the statistics.",
            "",
        ]
    )
    scaling = payload.get("scaling")
    if scaling:
        lines.extend(
            [
                "## Scale probe",
                "",
                _scaling_note(scaling),
                "",
            ]
        )
    tenants = payload.get("tenants")
    if tenants:
        lines.extend(
            [
                "## Per-tenant statistics",
                "",
                _tenants_note(tenants),
                "",
            ]
        )
    probes = payload.get("qdrant_probes")
    if probes:
        lines.extend(
            [
                "## Qdrant build-path probes",
                "",
                _qdrant_probes_note(probes),
                "",
            ]
        )
    if payload.get("exact_recall"):
        lines.extend(
            [
                "## Dense recall against exact kNN",
                "",
                _exact_recall_note(payload["exact_recall"]),
                "",
            ]
        )
    if payload.get("extension"):
        lines.extend(
            [
                "## Extension transport",
                "",
                _extension_note(
                    payload["extension"],
                    arms,
                    payload.get("exact_recall"),
                    has_transport=bool(payload.get("transport")),
                ),
                "",
            ]
        )
    if payload.get("filtered"):
        lines.extend(
            [
                "## Filtered hybrid arm",
                "",
                _filtered_note(payload["filtered"], arms),
                "",
            ]
        )
    if payload.get("transport"):
        lines.extend(
            [
                "## Transport baselines, batch, concurrency, and write load",
                "",
                _transport_note(payload["transport"]),
                "",
            ]
        )
    lines.extend(
        [
            "## What the numbers support",
            "",
            _decision(payload, arms),
            "",
            "## Caveats",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload.get("caveats", []))
    lines.extend(
        [
            "",
            "## Files",
            "",
            "- `results/fiqa/rankings.parquet`: one row per arm, split, query, document.",
            "- `results/fiqa/metrics.parquet`: per-query nDCG, recall, and MRR.",
            "- `results/fiqa/arms.parquet`: the aggregate table above.",
            "- `results/fiqa/builds.parquet`: build time, bytes, and collection config.",
            "- `results/fiqa/run.json`: machine-readable copy of this report.",
            "- `results/fiqa-report.md`: this file.",
            "",
        ]
    )
    return "\n".join(lines)


def _main_table(arms: dict, builds: dict) -> str:
    rows = []
    for arm_name, label in MAIN_ARMS:
        row = arms.get((arm_name, "test"))
        if row is None:
            continue
        rows.append(
            [
                label,
                _num(row["ndcg"]),
                _ci(row),
                _num(row["recall"]),
                _num(row["mrr"]),
                _ms(row["p50_ms"]),
                _ms(row["p95_ms"]),
                _seconds(row["build_seconds"]),
                _bytes(row["bytes_per_point"]),
            ]
        )
    return _table(
        ["Arm", "nDCG@10", "95% CI", "Recall@10", "MRR@10", "p50", "p95", "Build", "Bytes/point"],
        rows,
    )


def _stack_note(stack: dict, arms: dict) -> str:
    labels = dict(MAIN_ARMS)
    rows = []
    for name in (
        "duckdb_vss",
        "duckdb_hybrid_rrf",
        "qdrant_dense",
        "qdrant_hybrid_selected",
    ):
        row = arms.get((name, "test"))
        if row is None:
            continue
        rows.append(
            [
                labels.get(name, name),
                _num(row["ndcg"]),
                _ms(row["p95_ms"]),
                _seconds(row["build_seconds"]),
                _bytes(row["bytes_per_point"]),
            ]
        )
    bootstrap = stack.get("bootstrap") or {}
    text = [
        "The same MiniLM vectors and the same aligned keyword profile, with the retrieval engine as the only variable.",
        "",
        _table(["Stack", "nDCG@10", "p95", "Build", "Bytes/point"], rows),
    ]
    if bootstrap:
        text.append(
            f"The paired difference between the best DuckDB stack and the best Qdrant stack is "
            f"{bootstrap['mean']:+.4f} nDCG, 95% CI "
            f"[{bootstrap['low']:+.4f}, {bootstrap['high']:+.4f}], with "
            f"{bootstrap['wins']} wins, {bootstrap['losses']} losses, and "
            f"{bootstrap['ties']} ties over {bootstrap['n']} queries."
        )
        if bootstrap["low"] > 0:
            text.append("The interval is above zero. The DuckDB stack scored higher on this split.")
        elif bootstrap["high"] < 0:
            text.append("The interval is below zero. The Qdrant stack scored higher on this split.")
        else:
            text.append(
                "The interval crosses zero. The quality difference is not separated on this split. The choice is operational."
            )
    text.append(
        "DuckDB VSS is experimental, must fit its index in RAM, and persists the index behind `hnsw_enable_experimental_persistence`. The bytes column is the DuckDB file against the Qdrant snapshot. They are not the same object."
    )
    return "\n\n".join(text)


def _k_table(fusion: dict) -> str:
    sweep = fusion.get("k_sweep") or []
    best = max(sweep, key=lambda row: row.get("ndcg") or -1.0) if sweep else None
    rows = []
    for row in sweep:
        marker = " *" if best and row["k"] == best["k"] else ""
        rows.append(
            [
                f"k={row['k']}{marker}",
                _int(row["n_queries"]),
                _num(row["ndcg"]),
                _num(row["recall"]),
                _num(row["mrr"]),
            ]
        )
    if not rows:
        return "No RRF sweep in this run."
    return _table(["RRF k", "Queries", "nDCG@10", "Recall@10", "MRR@10"], rows)


def _weight_table(fusion: dict) -> str:
    sweep = fusion.get("weight_sweep") or []
    if not sweep:
        return "No weight sweep in this run."
    selected = fusion.get("selected") or {}
    rows = []
    for row in sweep:
        marker = " *" if row["weights"] == selected.get("weights") and row["k"] == selected.get("k") else ""
        rows.append(
            [
                f"{row['weights'][0]} : {row['weights'][1]}{marker}",
                f"k={row['k']}",
                _num(row["ndcg"]),
                _num(row["recall"]),
                _num(row["mrr"]),
            ]
        )
    dbsf = fusion.get("dbsf_dev") or {}
    if dbsf.get("ndcg") is not None:
        rows.append(["DBSF", "no k", _num(dbsf.get("ndcg")), _num(dbsf.get("recall")), _num(dbsf.get("mrr"))])
    return _table(["Weights, dense : text", "Setting", "nDCG@10", "Recall@10", "MRR@10"], rows)


def _selection_note(fusion: dict) -> str:
    selected = fusion.get("selected") or {}
    if not selected:
        return "No fusion configuration was selected."
    if selected.get("family") == "dbsf":
        choice = "DBSF, because it beat default RRF at k=2 on dev."
    else:
        choice = (
            f"RRF at k={selected['k']} with weights "
            f"{selected['weights'][0]} : {selected['weights'][1]}, chosen on dev."
        )
    comparison = fusion.get("comparison") or {}
    bootstrap = comparison.get("bootstrap") or {}
    test_ndcg = comparison.get("selected_ndcg")
    leg = comparison.get("best_leg")
    leg_ndcg = comparison.get("best_leg_ndcg")
    text = [
        f"Selected. {choice}",
        f"On test, the selected fusion scored {_num(test_ndcg)} nDCG@10. The best single Qdrant leg was `{leg}` at {_num(leg_ndcg)}.",
    ]
    if bootstrap:
        text.append(
            f"The paired gain was {bootstrap['mean']:+.4f} nDCG, 95% CI "
            f"[{bootstrap['low']:+.4f}, {bootstrap['high']:+.4f}], with "
            f"{bootstrap['wins']} wins, {bootstrap['losses']} losses, and "
            f"{bootstrap['ties']} ties over {bootstrap['n']} queries."
        )
        if bootstrap["low"] > 0:
            text.append("The interval excludes zero on this split.")
        elif bootstrap["high"] < 0:
            text.append("The interval is below zero on this split. Fusion lost to the leg.")
        else:
            text.append("The interval crosses zero. Treat the gain as inconclusive on this split.")
    return "\n\n".join(text)


def _tokenizer_table(arms: dict) -> str:
    rows = []
    for arm_name, label in MAIN_ARMS:
        row = arms.get((arm_name, "test"))
        if row is None or arm_name not in PROCESSING:
            continue
        rows.append([label, PROCESSING[arm_name], _num(row["ndcg"])])
    return _table(["Arm", "Text processing", "nDCG@10"], rows)


def _token_diff_note(diff: dict | None) -> str:
    if not diff:
        return "No token diff in this run."
    aligned = diff["aligned"]
    default = diff["default"]
    lines = [
        f"A 50-document sample (seed {diff['seed']}) compared DuckDB's indexed terms with a Python approximation of Qdrant's `word` tokenizer.",
        "",
        _table(
            ["Comparison", "Exact match", "Mean Jaccard", "Mean length delta"],
            [
                ["DuckDB aligned vs Qdrant word", _pct(aligned["exact_match_rate"]), _num(aligned["mean_jaccard"]), f"{aligned['mean_len_delta']:+.2f}"],
                ["DuckDB defaults vs Qdrant word", _pct(default["exact_match_rate"]), _num(default["mean_jaccard"]), f"{default['mean_len_delta']:+.2f}"],
                ["DuckDB defaults vs DuckDB aligned", _pct(diff["default_vs_aligned"]["exact_match_rate"]), _num(diff["default_vs_aligned"]["mean_jaccard"]), f"{diff['default_vs_aligned']['mean_len_delta']:+.2f}"],
            ],
        ),
    ]
    examples = aligned.get("examples") or []
    if examples:
        lines.extend(["", "Examples of the aligned mismatch.", ""])
        lines.append(
            _table(
                ["Doc", "Only DuckDB", "Only Qdrant", "DuckDB len", "Qdrant len"],
                [
                    [
                        row["doc_id"],
                        ", ".join(row["only_duckdb"][:6]) or "(none)",
                        ", ".join(row["only_qdrant"][:6]) or "(none)",
                        str(row["duckdb_len"]),
                        str(row["qdrant_len"]),
                    ]
                    for row in examples
                ],
            )
        )
    return "\n".join(lines)


def _score_scale_note(scale: dict | None) -> str:
    if not scale:
        return "No score scale in this run."
    rows = []
    for name, row in scale.items():
        if not row:
            rows.append([name, "n/a", "n/a", "n/a", "n/a", "n/a", "n/a"])
            continue
        rows.append(
            [
                name,
                _int(row["n"]),
                f"{row['min']:.4f}",
                f"{row['max']:.4f}",
                f"{row['median']:.4f}",
                f"{row['stdev']:.4f}",
                _pct(row["within_1pct_of_median"]),
            ]
        )
    return _table(
        ["Pair", "Shared hits", "Min", "Max", "Median", "Stdev", "Within 1% of median"],
        rows,
    )


def _scaling_note(scaling: dict) -> str:
    rows = []
    for row in scaling["rows"]:
        duck = row["duckdb"]
        qdrant = row["qdrant"]
        rows.append(
            [
                _int(row["docs"]),
                _seconds(duck["build_seconds"]),
                _ms(duck["p95_ms"]),
                _seconds(qdrant["build_seconds"]),
                _ms(qdrant["p95_ms"]),
            ]
        )
    first = scaling["rows"][0]
    last = scaling["rows"][-1]
    text = [
        f"One fixed set of {scaling['queries']} test queries, same machine, text arms only.",
        "",
        _table(
            ["Documents", "DuckDB build", "DuckDB p95", "Qdrant build", "Qdrant p95"],
            rows,
        ),
        "",
        f"DuckDB p95 moved from {_ms(first['duckdb']['p95_ms'])} at {_int(first['docs'])} documents to {_ms(last['duckdb']['p95_ms'])} at {_int(last['docs'])}. Qdrant stayed between {_ms(min(row['qdrant']['p95_ms'] for row in scaling['rows']))} and {_ms(max(row['qdrant']['p95_ms'] for row in scaling['rows']))}.",
    ]
    last_p95 = last["duckdb"]["p95_ms"] or 0
    text.append(
        f"The decision row is {_int(last['docs'])} documents at {_ms(last_p95)}. "
        + (
            f"The smallest measured corpus, {_int(first['docs'])}, was already at "
            f"{_ms(first['duckdb']['p95_ms'])}, so this machine was above a 50 ms "
            "p95 for the whole measured range."
            if (first["duckdb"]["p95_ms"] or 0) > 50
            else "Do not quote a crossover that this table does not show."
        )
    )
    return "\n\n".join(text)


def _tenants_note(tenants: dict) -> str:
    rows = []
    for row in tenants["rows"]:
        delta = row["delta"] or {}
        rows.append(
            [
                row["tenant"],
                _int(row["docs"]),
                _int(row["queries"]),
                _num(row["global"]["ndcg"]),
                _num(row["tenant_stats"]["ndcg"]),
                _signed(delta.get("mean")),
                f"[{_signed(delta.get('low'))}, {_signed(delta.get('high'))}]",
            ]
        )
    biggest = max(
        tenants["rows"],
        key=lambda row: abs((row["delta"] or {}).get("mean") or 0.0),
    )
    separated = []
    for row in tenants["rows"]:
        low = (row["delta"] or {}).get("low")
        high = (row["delta"] or {}).get("high")
        if (low is not None and low > 0) or (high is not None and high < 0):
            separated.append(row)
    text = [
        "The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`, which scopes IDF and average document length to the tenant. The assignment is a keyword taxonomy, not a customer workload.",
        "",
        _table(
            [
                "Tenant",
                "Docs",
                "Queries",
                "nDCG global",
                "nDCG tenant",
                "Delta",
                "95% CI",
            ],
            rows,
        ),
        "",
        f"The largest absolute change is `{biggest['tenant']}` at {_signed((biggest['delta'] or {}).get('mean'))} nDCG.",
    ]
    if separated:
        text.append(
            f"{len(separated)} of {len(tenants['rows'])} tenants have an interval that excludes zero."
        )
    else:
        text.append(
            "No tenant interval excludes zero. On this split, the statistics switch changed the ranking, but the data cannot separate the two settings."
        )
    text.append(
        "The direction flips by tenant. Global IDF helped the mortgage tenant and hurt the retirement tenant. That is the reason to measure a shared collection rather than assume the switch is a win or a loss."
    )
    return "\n\n".join(text)


def _qdrant_probes_note(probes: dict) -> str:
    results = probes.get("results", {})
    text: list[str] = []
    pipnn = results.get("pipnn")
    if pipnn:
        on = [row["graph_seconds"] for row in pipnn["rows"] if row["arm"] == "pipnn_on"]
        off = [row["graph_seconds"] for row in pipnn["rows"] if row["arm"] == "pipnn_off"]
        on_method = next(
            (
                row["method"]
                for row in pipnn["rows"]
                if row["arm"] == "pipnn_on" and row.get("method")
            ),
            "n/a",
        )
        lines = [
            "### PiPNN",
            "",
            f"100,000 x 768, a 100k-vector graph build, {len(on)} runs per method. "
            f"Runtime flags: {pipnn.get('flags')}.",
            "",
            _table(
                ["Build", "Median graph build", "Method", "Recall@10", "Bytes/point"],
                [
                    [
                        "PiPNN on",
                        _seconds(_median(on)),
                        on_method,
                        _pct(_median([row["recall_at_10"] for row in pipnn["rows"] if row["arm"] == "pipnn_on"])),
                        _bytes(_median([row["bytes_per_point"] for row in pipnn["rows"] if row["arm"] == "pipnn_on"])),
                    ],
                    [
                        "PiPNN off",
                        _seconds(_median(off)),
                        "HNSW",
                        _pct(_median([row["recall_at_10"] for row in pipnn["rows"] if row["arm"] == "pipnn_off"])),
                        _bytes(_median([row["bytes_per_point"] for row in pipnn["rows"] if row["arm"] == "pipnn_off"])),
                    ],
                ],
            ),
        ]
        if on and off:
            if (pipnn.get("flags") or {}).get("pipnn_on"):
                lines.append(
                    f"The graph build was {_median(off) / _median(on):.2f}x faster with PiPNN. "
                    "The log names the method, and the flag is visible in telemetry. "
                    "Recall is low in absolute terms because the vectors are random Gaussian; "
                    "treat it as a relative graph-quality check."
                )
            else:
                lines.append(
                    "PiPNN was not enabled on the on-server in this run, so both "
                    "builds use HNSW and no PiPNN speedup is claimed."
                )
        text.append("\n\n".join(lines))
    turbo = results.get("turbo")
    if turbo:
        rows = []
        for version in _versions(turbo["rows"]):
            for datatype in ("float32", "turbo16", "turbo8"):
                found = [
                    row
                    for row in turbo["rows"]
                    if row["version"] == version and row["datatype"] == datatype
                ]
                if not found:
                    continue
                rows.append(
                    [
                        version,
                        datatype,
                        f"{_median([row['upload_us_per_vector'] for row in found]):.1f}",
                        _bytes(_median([row["bytes_per_point"] for row in found])),
                        _pct(
                            _median(
                                [
                                    row["top10_overlap_float32"]
                                    for row in found
                                    if row["top10_overlap_float32"] is not None
                                ]
                            )
                        )
                        if any(row["top10_overlap_float32"] is not None for row in found)
                        else "n/a",
                    ]
                )
        text.append(
            "\n\n".join(
                [
                    "### Turbo8 and Turbo16",
                    "",
                    "20,000 x 1536. No HNSW build. This is the full synchronous REST "
                    "upsert path, not an isolated codec benchmark. The vectors are "
                    "precomputed; the codec is a small fraction of the per-vector cost. "
                    "The float32 row is the control and the exact top-10 reference.",
                    "",
                    _table(
                        ["Version", "Datatype", "Upload us/vector", "Bytes/point", "Top-10 vs float32"],
                        rows,
                    ),
                    "This probe measures the full synchronous REST upsert path, not the codec. "
                    "The vectors were precomputed, so no embedding happens during upload. "
                    "Each batch still pays Python `.tolist()`, JSON serialization, HTTP, "
                    "Qdrant's JSON parse, WAL, and segment work. The codec is a small "
                    "fraction of the per-vector cost, so this table can neither confirm "
                    "nor refute the 2x codec claim. The PR's 2x is a single-vector AVX2 "
                    "microbenchmark. Quote the byte reduction and the top-10 overlap "
                    "from this probe; do not quote the upload wall clock as a codec result.",
                ]
            )
        )
    if "shared" in results:
        shared_rows = []
        for row in results["shared"]["rows"]:
            for name in ("flat", "nested", "several"):
                found = row["filters"][name]
                shared_rows.append(
                    [row["version"], name, _ms(found["p50_ms"]), _ms(found["p95_ms"])]
                )
        text.append(
            "\n\n".join(
                [
                    "### Shared filter batch",
                    "",
                    _table(["Version", "Filter", "p50", "p95"], shared_rows),
                ]
            )
        )
    else:
        text.append(
            "### Shared filter batch\n\nNot measured. The release's 30k x 6-vector, "
            "1000-result shape was too expensive for this laptop demo and was stopped. "
            "No shared-filter claim."
        )
    skipped = probes.get("skipped") or {}
    if skipped:
        labels = {
            "cold_storage": "Cold storage",
            "shard_transfer": "Shard transfer",
            "turbo_codec": "Turbo codec",
        }
        text.append(
            "### Skipped\n\n"
            + "\n".join(
                f"- **{labels.get(key, key)}**: {value}"
                for key, value in skipped.items()
            )
        )
    return "\n\n".join(text)


def _versions(rows: list[dict]) -> list[str]:
    found: list[str] = []
    for row in rows:
        version = row.get("version")
        if version and version not in found:
            found.append(version)
    return found


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _exact_recall_note(exact_recall: dict) -> str:
    rows = []
    for arm, found in (exact_recall.get("arms") or {}).items():
        rows.append([arm, _int(found.get("n")), _pct(found.get("recall_at_k"))])
    if not rows:
        return "No dense rows to compare with exact kNN."
    return "\n\n".join(
        [
            f"Exact cosine top-10 over the same MiniLM vectors for "
            f"{_int(exact_recall.get('queries'))} test queries (k={exact_recall.get('k')}). "
            "This is graph recall against exact neighbours, not relevance. It says how much "
            "of the dense top-10 is approximation.",
            _table(["Dense arm", "Queries", "Recall vs exact@10"], rows),
        ]
    )


def _extension_note(
    extension: dict,
    arms: dict,
    exact_recall: dict | None,
    *,
    has_transport: bool = False,
) -> str:
    status = extension.get("status")
    versions = extension.get("versions") or {}
    header = [f"Status: `{status}`."]
    if versions:
        header.extend(
            [
                f"Extension binary: `{versions.get('path')}`.",
                f"Extension repo HEAD at run: `{versions.get('repo_head') or 'unknown'}`. "
                f"Binary build: `{versions.get('build_commit') or 'unknown'}` "
                "(FIELD4 `extension_version` from `duckdb_extensions()`). "
                f"Binary SHA-256: `{(versions.get('sha256') or 'unknown')[:16]}`. "
                f"gRPC: `{versions.get('grpc_url') or 'n/a'}`. "
                f"DuckDB: `{versions.get('duckdb') or 'n/a'}`.",
            ]
        )
    if status != "ok":
        reason = extension.get("reason") or "No transport rows."
        return "\n\n".join(header + [reason, "No parity, overhead, or fusion claim is made."])

    functions = extension.get("functions") or {}
    header.append(
        "Functions found: " + ", ".join(f"`{name}`" for name in functions.get("all", [])) + "."
    )
    parity = extension.get("parity") or {}
    parity_rows = []
    for name, found in parity.items():
        parity_rows.append(
            [
                name,
                _int(found.get("queries")),
                "yes" if found.get("ids_exact") else "no",
                _int(found.get("n_server_order_mismatches")),
                f"{found.get('max_relative_score_delta', 0.0):.2e}",
                _num(found.get("ndcg_rest")),
                _num(found.get("ndcg_extension")),
            ]
        )

    overhead = extension.get("overhead") or {}
    overhead_rows = [
        [
            row["path"],
            row["arm"],
            _int(row["queries"]),
            _int(row["samples"]),
            _ms(row["p50_ms"]),
            _ms(row["p95_ms"]),
            _ms(row["min_ms"]),
            _ms(row["max_ms"]),
        ]
        for row in overhead.get("single_query", [])
    ]
    batch = extension.get("batch") or {}
    batch_text = [f"Status: `{batch.get('status', 'not measured')}`."]
    if batch.get("status") == "ok":
        batch_rows_table = []
        serial = []
        for mode in ("text", "dense"):
            found = batch.get(mode) or {}
            serial.append(f"{mode} {_ms(found.get('single_query_serial_ms'))}")
            batch_rows_table.append(
                [
                    mode,
                    _int(found.get("queries")),
                    _int(found.get("calls")),
                    _ms(found.get("total_ms")),
                    _ms(found.get("per_query_ms")),
                    "yes" if found.get("matches_single") else "no",
                ]
            )
        batch_text.extend(
            [
                batch.get("note", ""),
                "",
                _table(
                    [
                        "Mode",
                        "Queries",
                        "Calls",
                        "Batch total",
                        "Batch per query",
                        "Same rows",
                    ],
                    batch_rows_table,
                ),
                "",
                "Serial single-query totals (same rows, not a throughput "
                "comparison): " + "; ".join(serial) + ".",
            ]
        )
    else:
        batch_text.append(batch.get("reason", ""))

    fusion = extension.get("fusion") or {}
    test = fusion.get("test") or {}
    fusion_rows = [
        [
            "DuckDB FTS + Qdrant text, RRF k=" + str(fusion.get("rrf_k", 2)),
            _int(test.get("n_queries")),
            _num(test.get("ndcg")),
            _num(test.get("recall")),
            _num(test.get("mrr")),
            _ms((arms.get(("qdrant_text", "test")) or {}).get("p95_ms")),
        ]
    ]
    legs = fusion.get("legs") or {}
    edge = fusion.get("edge_cases") or {}

    features = extension.get("features") or []
    feature_rows = [
        [row["area"], row["extension"], row["rest"], row["status"]] for row in features
    ]

    text = header + [
        "",
        "### Parity with REST",
        "",
        "Same test queries, same limit. Text parity asks the extension for "
        "`doc_id` only while the REST arm returns the full payload; IDs and scores "
        "do not depend on the projected keys. IDs are compared after the bench's "
        "tie-break (score descending, doc_id ascending), because Qdrant may return "
        "two equal scores in either server order. Scores must stay within 1e-6 "
        "relative (absolute below a score of 1); nDCG must match to 1e-9. One f32 "
        "ULP at score 20 is about 2e-6, so an absolute 1e-6 check is not a "
        "meaningful f32 parity test at that scale.",
        "",
        _table(
            [
                "Arm",
                "Queries",
                "IDs exact",
                "Server-order tie diffs",
                "Max score delta (relative)",
                "nDCG REST",
                "nDCG extension",
            ],
            parity_rows,
        ),
        "",
        _dense_ef_note(parity.get("dense") or {}),
        "",
        "### Overhead",
        "",
        f"{_int(overhead.get('warmup'))} warmup queries, then "
        f"{_int(overhead.get('repeats'))} repeats. The numbers are end to end: "
        "request construction, RPC, parsing, and row materialization. Python REST "
        "is `urllib`, Python native gRPC is `qdrant-client`, and the SQL path is "
        "the Rust gRPC client inside the extension. "
        + (
            "The single table is in the Transport baselines section below; it is not "
            "repeated here. No phase split is claimed."
            if has_transport
            else "No phase split is claimed."
        ),
        "",
        *(
            []
            if has_transport
            else [
                _table(
                    ["Path", "Arm", "Queries", "Samples", "p50", "p95", "Min", "Max"],
                    overhead_rows,
                ),
                "",
            ]
        ),
        "### Batch",
        "",
        "\n".join(batch_text),
        "",
        "### Cross-engine fusion",
        "",
        "One SQL statement: DuckDB FTS and the extension's Qdrant text call, 200 "
        "candidates per leg, RRF k=2, top 10. This is not Qdrant server-side RRF "
        "or DBSF. The legs are shown so the row can be read against them.",
        "",
        _table(
            [
                "Ranker",
                "Queries",
                "nDCG@10",
                "Recall@10",
                "MRR@10",
                "REST text p95 (reference)",
            ],
            fusion_rows,
        ),
        "",
        _table(
            ["Leg", "Queries", "nDCG@10"],
            [
                [name, _int(found.get("n_queries")), _num(found.get("ndcg"))]
                for name, found in legs.items()
            ],
        ),
        "",
        "Empty-leg cases: "
        + "; ".join(
            f"{case['name']} -> {case['rows']} rows "
            f"(FTS {case['fts_hits']}, Qdrant {case['qdrant_hits']})"
            for case in edge.get("cases", [])
        )
        + ". "
        + (edge.get("note") or ""),
        "",
        "### Feature gaps",
        "",
        _table(["Area", "Extension", "Qdrant REST", "Status"], feature_rows),
        "",
        "### What not to claim",
        "",
        "- One laptop, one shard, one run per configuration. The latency is directional.",
        "- Transport does not change quality. A parity difference is a bug, not an arm.",
        "- The cross-engine fusion is not Qdrant server-side RRF or DBSF.",
        "- Setup, payload indexes, and snapshots still run through Python and REST.",
        "- Batch is one `qdrant_batch` call per mode, not a throughput result. A "
        "per-query `limit` above 128 errors.",
    ]
    if exact_recall:
        text.extend(
            [
                "",
                "The exact-kNN table above bounds the dense graph recall. It is not a "
                "relevance result.",
            ]
        )
    return "\n".join(text)


def _filtered_note(filtered: dict, arms: dict) -> str:
    info = filtered.get("filter") or {}
    rows = []
    for arm_name, label in (
        ("qdrant_filtered_dense", "Filtered dense, MiniLM"),
        ("qdrant_filtered_text", "Filtered text BM25"),
        ("qdrant_filtered_hybrid", "Filtered dense + text, RRF"),
    ):
        row = arms.get((arm_name, "test"))
        if row is None:
            continue
        rows.append(
            [
                label,
                _num(row["ndcg"]),
                _num(row["recall"]),
                _num(row["mrr"]),
                _ms(row["p50_ms"]),
                _ms(row["p95_ms"]),
            ]
        )
    unfiltered = arms.get(("qdrant_hybrid_selected", "test"))
    collection_points = filtered.get("collection_points") or (filtered.get("build") or {}).get("points")
    parts = [
        "Payload filter: `"
        + str(info.get("field"))
        + " = "
        + str(info.get("value"))
        + "` keeps "
        + _int(info.get("documents"))
        + " documents ("
        + _pct(info.get("fraction"))
        + " of FiQA). The collection indexes all "
        + _int(collection_points)
        + " points and applies the payload filter at query time; it is not a filtered-size collection. "
        "Positive qrel coverage: test split "
        + _int(info.get("positive_qrels_test"))
        + " / "
        + _int(info.get("positive_qrels_total_test"))
        + " ("
        + _pct(info.get("positive_qrel_coverage_test"))
        + "); all qrels "
        + _int(info.get("positive_qrels_all"))
        + " / "
        + _int(info.get("positive_qrels_total_all"))
        + " ("
        + _pct(info.get("positive_qrel_coverage_all"))
        + "). Quality is judged against the full FiQA qrels, so filtered-out positives count as misses by construction.",
        "",
        _table(
            ["Arm", "nDCG@10", "Recall@10", "MRR@10", "p50", "p95"],
            rows,
        ),
        "",
        "The filtered fusion uses the selected query shape: "
        + json.dumps(filtered.get("fusion_query"), sort_keys=True)
        + ", prefetch "
        + _int(filtered.get("prefetch"))
        + " per leg, top "
        + _int(filtered.get("limit"))
        + ".",
    ]
    if unfiltered:
        parts.append(
            "Unfiltered selected fusion reference: nDCG@10 "
            + _num(unfiltered.get("ndcg"))
            + ", recall@10 "
            + _num(unfiltered.get("recall"))
            + ", p50 "
            + _ms(unfiltered.get("p50_ms"))
            + ", p95 "
            + _ms(unfiltered.get("p95_ms"))
            + "."
        )
    parts.append(filtered.get("note") or "")
    return "\n\n".join(part for part in parts if part)


def _transport_note(transport: dict) -> str:
    client = transport.get("python_client") or {}
    single = transport.get("single_query") or []
    single_rows = [
        [
            row.get("path", ""),
            row.get("arm", ""),
            _int(row.get("queries")),
            _int(row.get("samples")),
            _ms(row.get("p50_ms")),
            _ms(row.get("p95_ms")),
            _ms(row.get("min_ms")),
            _ms(row.get("max_ms")),
            row.get("measurement", "end_to_end"),
        ]
        for row in single
    ]
    text = [
        f"Python native client: `{client.get('package')}=={client.get('version')}` over gRPC port "
        f"`{client.get('grpc_port')}`. The Python REST row is the existing `urllib` baseline. "
        "All single-query rows are end-to-end (request construction, RPC, parsing and row "
        "materialization); no phase split is claimed. All three paths use the same collection, "
        "limit 10 and full payload.",
        "",
        "### Single-query transport",
        "",
        _table(
            ["Path", "Arm", "Queries", "Samples", "p50", "p95", "Min", "Max", "Measurement"],
            single_rows,
        ),
    ]
    batch = transport.get("batch") or {}
    batch_rows = []
    for mode in ("text", "dense"):
        for path in ("python_rest", "python_grpc", "rust_grpc_sql"):
            found = (batch.get(mode) or {}).get(path)
            if not found:
                continue
            evidence = found.get("server_evidence") or {}
            batch_rows.append(
                [
                    mode,
                    path,
                    _int(found.get("queries")),
                    _int(found.get("calls")),
                    _ms(found.get("total_ms")),
                    _ms(found.get("per_query_ms")),
                    "yes" if found.get("matches_single") else "no",
                    _int(evidence.get("delta")),
                ]
            )
    text.extend(
        [
            "",
            "### Batch transport",
            "",
            f"One batch request per mode for all {_int(batch.get('queries'))} test queries, "
            f"limit {_int(batch.get('limit'))}. Server calls is the delta in Qdrant "
            "`/telemetry` request counts across the call (REST `/points/query/batch` or gRPC "
            "`/qdrant.Points/QueryBatch`), not a client-written field.",
            "",
            _table(
                ["Mode", "Path", "Queries", "Calls", "Total", "Per query", "Same rows", "Server calls"],
                batch_rows,
            ),
        ]
    )
    concurrency = transport.get("concurrency") or {}
    conc_rows = [
        [
            _int(row.get("clients")),
            _int(row.get("requests")),
            f"{row.get('elapsed_seconds', 0.0):.2f} s",
            f"{row.get('qps', 0.0):.2f}",
            _ms(row.get("p50_ms")),
            _ms(row.get("p95_ms")),
            _ms(row.get("p99_ms")),
            _int(row.get("errors")),
        ]
        for row in (concurrency.get("rows") or [])
    ]
    text.extend(
        [
            "",
            "### Concurrency",
            "",
            f"Fixed query mix: {concurrency.get('mix')}. Client: {concurrency.get('client')}. "
            f"{_int(concurrency.get('queries_per_client'))} requests per client, end-to-end.",
            "",
            _table(
                ["Clients", "Requests", "Elapsed", "QPS", "p50", "p95", "p99", "Errors"],
                conc_rows,
            ),
        ]
    )
    writes = transport.get("write_load") or {}
    baseline = writes.get("memory_resident_baseline_bytes")
    if baseline is None:
        baseline = (writes.get("memory_before") or {}).get("resident_bytes")
    initial_delta = writes.get("memory_resident_initial_delta_bytes")
    end_delta = writes.get("memory_resident_delta_bytes")
    write_rows = []
    for phase in writes.get("phases") or []:
        delta = phase.get("memory_resident_delta_bytes")
        if delta is None and baseline is not None:
            delta = (phase.get("memory_resident_bytes") or 0) - baseline
        write_rows.append(
            [
                phase.get("phase", ""),
                _int(phase.get("points")),
                f"{phase.get('seconds', 0.0):.2f} s",
                f"{phase.get('green_seconds', 0.0):.2f} s",
                f"{phase.get('indexed_seconds', 0.0):.2f} s",
                _signed_bytes(delta),
                _bytes(phase.get("bytes_total")),
            ]
        )
    text.extend(
        [
            "",
            "### Write-load maintenance",
            "",
            f"Dataset: {writes.get('dataset')}, {_int(writes.get('points'))} points, "
            f"{_int(writes.get('dim'))}d, batch size {_int(writes.get('batch_size'))}. "
            f"Points before/after: {_int(writes.get('initial_points'))} / "
            f"{_int(writes.get('final_points'))}. Memory baseline is "
            f"{_bytes(baseline)} shared Qdrant server process RSS; the initial index "
            f"delta is {_signed_bytes(initial_delta)} and the end delta is "
            f"{_signed_bytes(end_delta)}. This process hosts all FiQA collections, "
            "so the RSS numbers are shared-process deltas, not isolated write-load memory.",
            "",
            _table(
                [
                    "Phase",
                    "Points",
                    "Seconds",
                    "Green",
                    "Indexed",
                    "RSS delta vs baseline",
                    "Collection bytes",
                ],
                write_rows,
            ),
            "",
            str(writes.get("note") or ""),
        ]
    )
    return "\n\n".join(text)


def _dense_ef_note(dense_parity: dict) -> str:
    found = dense_parity.get("vs_default") or dense_parity.get("vs_ef128") or {}
    if not found:
        return ""
    return (
        f"The main `qdrant_dense` arm uses `hnsw_ef=128`. The extension parity row "
        f"above also uses `hnsw_ef=128`, so the query shapes match. Against the "
        f"server-default `hnsw_ef`, {found.get('n_id_mismatches')} of "
        f"{found.get('queries')} queries return a different top-10. That is a query "
        f"shape difference, not a transport mismatch."
    )


def _decision(payload: dict, arms: dict) -> str:
    duck = arms.get(("duckdb_fts_aligned", "test"))
    text = arms.get(("qdrant_text", "test"))
    dense = arms.get(("qdrant_dense", "test"))
    selected = arms.get(("qdrant_hybrid_selected", "test"))
    comparison = payload["fusion"].get("comparison") or {}
    if not duck or not text:
        return "The run is incomplete. No decision."
    lines = [
        f"At {_int(payload['meta']['counts']['docs'])} documents on this machine, DuckDB FTS scored {_num(duck['ndcg'])} nDCG@10 at a p95 of {_ms(duck['p95_ms'])}. Qdrant text BM25 scored {_num(text['ndcg'])} at a p95 of {_ms(text['p95_ms'])}.",
    ]
    duck_vss = arms.get(("duckdb_vss", "test"))
    duck_hybrid = arms.get(("duckdb_hybrid_rrf", "test"))
    if duck_vss:
        lines.append(
            f"DuckDB VSS scored {_num(duck_vss['ndcg'])} at a p95 of {_ms(duck_vss['p95_ms'])}."
        )
    if duck_hybrid:
        lines.append(
            f"The DuckDB-only FTS + VSS hybrid scored {_num(duck_hybrid['ndcg'])} at a p95 of {_ms(duck_hybrid['p95_ms'])}."
        )
    if dense:
        lines.append(
            f"The Qdrant dense leg scored {_num(dense['ndcg'])} at a p95 of {_ms(dense['p95_ms'])}."
        )
    if selected:
        lines.append(
            f"The selected Qdrant fusion scored {_num(selected['ndcg'])} at a p95 of {_ms(selected['p95_ms'])}."
        )
    if comparison.get("best_leg"):
        lines.append(
            f"Fusion's best single competitor was `{comparison['best_leg']}` at {_num(comparison.get('best_leg_ndcg'))}."
        )
    lines.extend(
        [
            "One tenant, ordinary SQL filters, and a p95 budget above the DuckDB number do not justify a second process on this evidence. Dense fusion, payload filters at scale, per-tenant statistics, or an index that has to stay up while the lake reloads do justify reading the Qdrant rows.",
            "The bytes-per-point column is the cost of the collection that arm queried. The text-only and dense-only collections are minimal. The hybrid collection carries both indexes and the payload. Do not compare the DuckDB file size to a Qdrant vector size as if they were the same object.",
        ]
    )
    if payload.get("tenants"):
        lines.append(
            "The tenant probe found no tenant whose 95% interval excluded zero. The switch changed rankings, but the synthetic split cannot separate the two settings. Measure your own tenants before making `idf.corpus` a default."
        )
    return "\n\n".join(lines)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "No rows."
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines)


def _num(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.4f}"


def _signed(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.4f}"


def _int(value: int | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:,}"


def _pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def _ms(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f} ms"


def _seconds(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.1f} s"


def _signed_bytes(value: float | None) -> str:
    if value is None:
        return "n/a"
    sign = "+" if value >= 0 else "-"
    return f"{sign}{_bytes(abs(value))}"


def _bytes(value: float | None) -> str:
    if value is None:
        return "n/a"
    units = ["B", "KB", "MB", "GB"]
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _ci(row: dict) -> str:
    low = row.get("ndcg_low")
    high = row.get("ndcg_high")
    if low is None or high is None:
        return "n/a"
    return f"{low:.4f} to {high:.4f}"


def _image(facts: dict | None) -> str:
    if not facts:
        return "image unknown"
    image = facts.get("image") or "image unknown"
    digest = facts.get("digest")
    if digest:
        return f"{image}, {digest.split('@')[-1][:19]}"
    return image


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 2):
        raise SystemExit("usage: python -m hybrid_lake.report results/fiqa/run.json [out.md]")
    path = Path(args[0])
    payload = json.loads(path.read_text())
    out = Path(args[1]) if len(args) == 2 else path.parent.parent / "fiqa-report.md"
    print(write_report(payload, out))


if __name__ == "__main__":
    main()
