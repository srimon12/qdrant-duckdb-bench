"""Machine, version, and timestamp facts that every result row cites."""

from __future__ import annotations

import os
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def repo_path(path: str | Path) -> str:
    """Record a path without publishing the local disk layout.

    Paths inside the repo become repo-relative. A path outside it becomes
    relative to the repo root with `..`, which is the same shape the Makefile
    uses for the extension checkout. A path on another drive has no relative
    form, so it becomes a placeholder that keeps the file name only.
    """
    try:
        relative = os.path.relpath(Path(path).resolve(), ROOT)
    except ValueError:
        return f"<outside-repo>/{Path(path).name}"
    return Path(relative).as_posix()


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


def _docker_format(prefix: list[str], target: str, fmt: str) -> str | None:
    try:
        out = subprocess.run(
            [*prefix, "inspect", "--format", fmt, target],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    return out.stdout.strip()


def qdrant_image(container: str = "hybrid-lake-qdrant") -> dict:
    facts: dict = {"container": container, "image": None, "digest": None}
    prefixes = [["docker"]]
    if os.name == "nt":
        # Docker runs in WSL on Windows, so the CLI is not on the Windows PATH.
        prefixes.append(["wsl.exe", "-e", "docker"])
    for prefix in prefixes:
        image = _docker_format(prefix, container, "{{.Config.Image}}")
        if image:
            facts["image"] = image
            facts["digest"] = _docker_format(
                prefix, image, "{{index .RepoDigests 0}}"
            )
            break
    return facts


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def versions(qdrant_version: str, qdrant_commit: str) -> dict:
    return {
        "duckdb_python": duckdb_version(),
        "duckdb_cli": cli_version(),
        "qdrant": qdrant_version,
        "qdrant_commit": qdrant_commit,
        "qdrant_image": qdrant_image(),
    }


def versions_match(payload: dict, ancillary: dict) -> bool:
    expected = (payload.get("meta") or {}).get("versions")
    found = ancillary.get("versions")
    return bool(found) and found == expected
