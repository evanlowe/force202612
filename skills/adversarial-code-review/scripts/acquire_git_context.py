#!/usr/bin/env python3
"""Shallow-fetch pinned review commits with bounded resources."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import SplitResult, urlsplit


SHA = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024
DEFAULT_MIN_FREE_BYTES = 256 * 1024 * 1024


def pinned_sha(value: str) -> str:
    if not SHA.fullmatch(value):
        raise argparse.ArgumentTypeError("expected a complete 40- or 64-character commit SHA")
    return value.lower()


def positive_finite(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("expected a finite positive number")
    return parsed


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return parsed


def host_key(parsed: SplitResult) -> str:
    hostname = parsed.hostname
    if hostname is None:
        raise ValueError("URL has no host")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("URL has an invalid port") from error
    normalized = hostname.rstrip(".").lower()
    return f"{normalized}:{port}" if port is not None else normalized


def normalize_allowed_host(value: str) -> str:
    if any(character in value for character in "/?#@\r\n\0"):
        raise argparse.ArgumentTypeError("expected a host or host:port")
    try:
        return host_key(urlsplit(f"//{value}"))
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validated_repository_url(value: str, allowed_hosts: set[str]) -> str:
    if any(character in value for character in "\r\n\0"):
        raise ValueError("repository URL contains a control character")
    parsed = urlsplit(value)
    if parsed.scheme.lower() != "https":
        raise ValueError("repository URL must use HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("repository URL must not contain userinfo")
    if parsed.query or parsed.fragment:
        raise ValueError("repository URL must not contain a query or fragment")
    if not parsed.path or parsed.path == "/":
        raise ValueError("repository URL must contain a repository path")
    if host_key(parsed) not in allowed_hosts:
        raise ValueError("repository URL host is not in --allowed-host")
    return value


def directory_size(root: Path) -> int:
    total = 0
    for directory, _, filenames in os.walk(root):
        for filename in filenames:
            try:
                total += (Path(directory) / filename).stat().st_size
            except FileNotFoundError:
                continue
    return total


def git_environment(extra_header: str | None) -> dict[str, str]:
    environment = os.environ.copy()
    for key in tuple(environment):
        if key.startswith("GIT_CONFIG_"):
            del environment[key]
    environment.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "Never",
            "GIT_LFS_SKIP_SMUDGE": "1",
        }
    )
    if extra_header is not None:
        if any(character in extra_header for character in "\r\n\0"):
            raise ValueError("credential header contains a control character")
        environment.update(
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": extra_header,
            }
        )
    return environment


def terminate(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run_git(
    arguments: list[str],
    deadline: float,
    *,
    environment: dict[str, str],
    quota_root: Path | None = None,
    max_bytes: int | None = None,
    min_free_bytes: int | None = None,
    capture_output: bool = False,
) -> str:
    # shell=False and a fixed executable keep repository-controlled values as argv data.
    process = subprocess.Popen(  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
        ["git", *arguments],
        env=environment,
        start_new_session=True,
        stdout=subprocess.PIPE if capture_output else None,
        stderr=subprocess.PIPE if capture_output else None,
    )
    while process.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            terminate(process)
            raise RuntimeError(f"git command timed out: {arguments[0]}")
        if quota_root is not None and max_bytes is not None:
            used = directory_size(quota_root)
            if used > max_bytes:
                terminate(process)
                raise RuntimeError(
                    f"repository exceeded byte limit ({used} > {max_bytes}): "
                    f"{arguments[0]}"
                )
            if (
                min_free_bytes is not None
                and shutil.disk_usage(quota_root).free < min_free_bytes
            ):
                terminate(process)
                raise RuntimeError(
                    f"filesystem free space fell below reserve ({min_free_bytes} bytes): "
                    f"{arguments[0]}"
                )
        time.sleep(min(0.1, remaining))

    stdout, stderr = process.communicate()
    if quota_root is not None and max_bytes is not None:
        used = directory_size(quota_root)
        if used > max_bytes:
            raise RuntimeError(
                f"repository exceeded byte limit ({used} > {max_bytes}): "
                f"{arguments[0]}"
            )
    if process.returncode != 0:
        detail = (stderr or b"").decode(errors="replace").strip()
        message = f"git command failed with exit code {process.returncode}: {arguments[0]}"
        raise RuntimeError(f"{message}: {detail}" if detail else message)
    return (stdout or b"").decode(errors="replace").strip()


def resolved(
    repo: Path,
    ref: str,
    deadline: float,
    environment: dict[str, str],
) -> str:
    return run_git(
        ["-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}"],
        deadline,
        environment=environment,
        capture_output=True,
    ).lower()


def optional_header(environment_name: str | None) -> str | None:
    if environment_name is None:
        return None
    value = os.environ.get(environment_name)
    if value is None:
        raise ValueError(f"credential environment variable is not set: {environment_name}")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--head-repository-url")
    parser.add_argument("--allowed-host", required=True, action="append", type=normalize_allowed_host)
    parser.add_argument("--head-sha", required=True, type=pinned_sha)
    parser.add_argument("--base-sha", required=True, type=pinned_sha)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--timeout", type=positive_finite, default=180.0)
    parser.add_argument("--max-bytes", type=positive_integer, default=DEFAULT_MAX_BYTES)
    parser.add_argument(
        "--min-free-bytes",
        type=positive_integer,
        default=DEFAULT_MIN_FREE_BYTES,
    )
    parser.add_argument("--http-extra-header-env")
    parser.add_argument("--head-http-extra-header-env")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    allowed_hosts = set(args.allowed_host)
    try:
        base_url = validated_repository_url(args.repository_url, allowed_hosts)
        head_url = validated_repository_url(
            args.head_repository_url or base_url,
            allowed_hosts,
        )
        base_header = optional_header(args.http_extra_header_env)
        head_header = optional_header(
            args.head_http_extra_header_env or args.http_extra_header_env
        )
        base_environment = git_environment(base_header)
        head_environment = git_environment(head_header)
    except ValueError as error:
        raise SystemExit(str(error)) from error

    started = time.monotonic()
    deadline = started + args.timeout
    if args.destination is None:
        review_root = Path(tempfile.mkdtemp(prefix="adversarial-review-", dir="/tmp"))
        repo = review_root / "repo"
        cleanup_root = review_root
    else:
        repo = args.destination.resolve()
        cleanup_root = repo
    if repo.exists() and (not repo.is_dir() or any(repo.iterdir())):
        raise SystemExit(f"destination is not an empty directory: {repo}")
    try:
        repo.mkdir(parents=True, exist_ok=True)
        run_git(
            ["-C", str(repo), "init", "-q"],
            deadline,
            environment=base_environment,
        )
        run_git(
            ["-C", str(repo), "remote", "add", "base", base_url],
            deadline,
            environment=base_environment,
        )
        run_git(
            ["-C", str(repo), "remote", "add", "head", head_url],
            deadline,
            environment=head_environment,
        )
        run_git(
            [
                "-c",
                "http.followRedirects=false",
                "-C",
                str(repo),
                "fetch",
                "--progress",
                "--depth=1",
                "base",
                f"{args.base_sha}:refs/remotes/review/base",
            ],
            deadline,
            environment=base_environment,
            quota_root=repo,
            max_bytes=args.max_bytes,
            min_free_bytes=args.min_free_bytes,
        )
        run_git(
            [
                "-c",
                "http.followRedirects=false",
                "-C",
                str(repo),
                "fetch",
                "--progress",
                "--depth=1",
                "head",
                f"{args.head_sha}:refs/remotes/review/head",
            ],
            deadline,
            environment=head_environment,
            quota_root=repo,
            max_bytes=args.max_bytes,
            min_free_bytes=args.min_free_bytes,
        )

        actual_head = resolved(repo, "refs/remotes/review/head", deadline, head_environment)
        actual_base = resolved(repo, "refs/remotes/review/base", deadline, base_environment)
        if actual_head != args.head_sha or actual_base != args.base_sha:
            raise RuntimeError(
                "pinned commit mismatch: "
                f"head={actual_head} base={actual_base}"
            )
        run_git(
            [
                "-c",
                "filter.lfs.smudge=",
                "-c",
                "filter.lfs.process=",
                "-c",
                "filter.lfs.required=false",
                "-C",
                str(repo),
                "checkout",
                "--detach",
                "refs/remotes/review/head",
            ],
            deadline,
            environment=head_environment,
            quota_root=repo,
            max_bytes=args.max_bytes,
            min_free_bytes=args.min_free_bytes,
        )
    except (OSError, RuntimeError, ValueError) as error:
        shutil.rmtree(cleanup_root, ignore_errors=True)
        raise SystemExit(f"acquisition failed; partial repository removed: {error}") from error

    print(
        json.dumps(
            {
                "repository": str(repo),
                "head_sha": actual_head,
                "base_sha": actual_base,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "bytes_on_disk": directory_size(repo),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
