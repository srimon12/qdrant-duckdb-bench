"""Download a BEIR dataset and convert it for the bench."""

from __future__ import annotations

import argparse
import json

from hybrid_lake.corpus import DATASETS, download


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(DATASETS))
    parser.add_argument("--force", action="store_true", help="download and extract again")
    args = parser.parse_args(argv)

    out_dir = download(args.name, force=args.force)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    for filename in ("docs.jsonl", "queries.jsonl", "qrels.jsonl", "manifest.json"):
        print(out_dir / filename)

    counts = manifest["counts"]
    print(
        f"docs={counts['docs']} queries={counts['queries']} qrels={counts['qrels']} "
        f"judged_queries={counts['judged_queries']} dropped_qrels={manifest['dropped_qrels']}"
    )


if __name__ == "__main__":
    main()
