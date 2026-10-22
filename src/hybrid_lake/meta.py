"""Machine, version, and timestamp facts that every result row cites."""

from __future__ import annotations

import os
import platform
import subprocess
from datetime import datetime, timezone


def machine() -> dict:
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }


def duckdb_version() -> str:
    import duckdb

    version = duckdb.__version__
    if not version.startswith("2.0"):
        raise SystemExit(f"Python duckdb is {version}. This bench requires 2.0.x.")
    return version


def cli_version() -> str:
    try:
        out = subprocess.check_output(
            ["duckdb", "-no-agent", "--version"],
            text=True,
            stderr=subprocess.STDOUT,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return f"unavailable ({exc})"
    return " ".join(out.split())


def qdrant_image(container: str = "hybrid-lake-qdrant") -> dict:
    facts: dict = {"container": container, "image": None, "digest": None}
    for key, fmt in (
        ("image", "{{.Config.Image}}"),
        ("digest", "{{index .RepoDigests 0}}"),
    ):
        try:
            out = subprocess.run(
                ["docker", "inspect", "--format", fmt, container],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if out.returncode == 0:
            facts[key] = out.stdout.strip()
    return facts


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
