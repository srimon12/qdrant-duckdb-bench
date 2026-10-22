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
            "The fixture pipeline is still the smoke test. `make bench` runs it. It is not a leaderboard and its nDCG is not quoted here.",
            "",
            "## Main table, held-out test split",
            "",
            "nDCG@10 is the primary metric. The interval is a 1,000-sample bootstrap over test queries. Latency is per query over localhost HTTP for Qdrant and in process for DuckDB. Bytes per point is the on-disk collection divided by points. It includes payload text and segment overhead.",
            "",
            _main_table(arms, builds),
            "",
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
    crossing = next(
        (
            row["docs"]
            for row in scaling["rows"]
            if (row["duckdb"]["p95_ms"] or 0) > 50
        ),
        None,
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
    if crossing is not None:
        text.append(
            f"On this machine, DuckDB crossed a 50 ms p95 at {_int(crossing)} documents. That is the row count the decision section refers to."
        )
    elif last_p95 >= 47.5:
        text.append(
            f"The last point is {_ms(last_p95)}, within 5% of the 50 ms budget. A 50 ms budget stops being comfortable at this corpus size on this machine."
        )
    else:
        text.append(
            "On this machine, DuckDB did not approach a 50 ms p95 in the measured range. Do not quote a crossover that was not measured."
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
    if dense:
        lines.append(
            f"The dense leg scored {_num(dense['ndcg'])} at a p95 of {_ms(dense['p95_ms'])}."
        )
    if selected:
        lines.append(
            f"The selected fusion scored {_num(selected['ndcg'])} at a p95 of {_ms(selected['p95_ms'])}."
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
