#!/usr/bin/env python3
"""Shallow-fetch pinned review commits with a portable hard timeout."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path


SHA = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")


def pinned_sha(value: str) -> str:
    if not SHA.fullmatch(value):
        raise argparse.ArgumentTypeError("expected a complete 40- or 64-character commit SHA")
    return value.lower()


def run(command: list[str], timeout: float, *, cwd: Path | None = None) -> None:
    process = subprocess.Popen(command, cwd=cwd, start_new_session=True)
    try:
        return_code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise SystemExit(f"command timed out after {timeout:g}s: {command[0]}") from error
    if return_code != 0:
        raise SystemExit(f"command failed with exit code {return_code}: {command[0]}")


def resolved(repo: Path, ref: str, timeout: float) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise SystemExit(f"git rev-parse timed out after {timeout:g}s") from error
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr.strip() or f"cannot resolve {ref}") from error
    return result.stdout.strip().lower()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--head-sha", required=True, type=pinned_sha)
    parser.add_argument("--base-sha", required=True, type=pinned_sha)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if any(character in args.repository_url for character in "\r\n\0"):
        parser.error("--repository-url contains a control character")
    return args


def main() -> None:
    args = parse_args()
    started = time.monotonic()
    if args.destination is None:
        review_root = Path(tempfile.mkdtemp(prefix="adversarial-review-", dir="/tmp"))
        repo = review_root / "repo"
    else:
        repo = args.destination.resolve()
        review_root = repo.parent
    if repo.exists() and any(repo.iterdir()):
        raise SystemExit(f"destination is not empty: {repo}")
    repo.mkdir(parents=True, exist_ok=True)

    run(["git", "-C", str(repo), "init", "-q"], args.timeout)
    run(["git", "-C", str(repo), "remote", "add", "origin", args.repository_url], args.timeout)
    run(
        [
            "git",
            "-C",
            str(repo),
            "fetch",
            "--progress",
            "--depth=1",
            "origin",
            f"{args.head_sha}:refs/remotes/origin/review-head",
            f"{args.base_sha}:refs/remotes/origin/review-base",
        ],
        args.timeout,
    )

    actual_head = resolved(repo, "refs/remotes/origin/review-head", args.timeout)
    actual_base = resolved(repo, "refs/remotes/origin/review-base", args.timeout)
    if actual_head != args.head_sha or actual_base != args.base_sha:
        raise SystemExit(
            "pinned commit mismatch: "
            f"head={actual_head} base={actual_base}"
        )
    run(
        ["git", "-C", str(repo), "checkout", "--detach", "refs/remotes/origin/review-head"],
        args.timeout,
    )
    print(
        json.dumps(
            {
                "repository": str(repo),
                "head_sha": actual_head,
                "base_sha": actual_base,
                "elapsed_seconds": round(time.monotonic() - started, 3),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
