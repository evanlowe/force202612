#!/usr/bin/env python3

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import acquire_git_context as subject


HEAD_SHA = "1" * 40
BASE_SHA = "2" * 40


class ArgumentValidationTest(unittest.TestCase):
    def test_timeout_rejects_non_finite_and_non_positive_values(self) -> None:
        for value in ("nan", "inf", "-inf", "0", "-1"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                subject.positive_finite(value)

    def test_repository_url_requires_https_without_secrets(self) -> None:
        allowed = {"github.com"}
        self.assertEqual(
            subject.validated_repository_url(
                "https://github.com/example/project.git",
                allowed,
            ),
            "https://github.com/example/project.git",
        )
        for value in (
            "file:///tmp/project",
            "ssh://github.com/example/project.git",
            "https://token@github.com/example/project.git",
            "https://github.com/example/project.git?token=secret",
            "https://internal.example/project.git",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                subject.validated_repository_url(value, allowed)

    def test_git_environment_isolated_and_credential_stays_in_environment(self) -> None:
        with mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "99"}, clear=False):
            environment = subject.git_environment("Authorization: Bearer secret")
        self.assertEqual(environment["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(environment["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(environment["GIT_LFS_SKIP_SMUDGE"], "1")
        self.assertEqual(environment["GIT_CONFIG_COUNT"], "1")
        self.assertEqual(
            environment["GIT_CONFIG_VALUE_0"],
            "Authorization: Bearer secret",
        )


class AcquisitionTest(unittest.TestCase):
    def arguments(self, destination: Path) -> list[str]:
        return [
            "acquire_git_context.py",
            "--repository-url",
            "https://github.com/base/project.git",
            "--head-repository-url",
            "https://github.com/fork/project.git",
            "--allowed-host",
            "github.com",
            "--head-sha",
            HEAD_SHA,
            "--base-sha",
            BASE_SHA,
            "--destination",
            str(destination),
        ]

    def test_fork_uses_separate_remotes_and_disables_checkout_filters(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "repo"
            with (
                mock.patch.object(sys, "argv", self.arguments(destination)),
                mock.patch.object(subject, "run_git") as run_git,
                mock.patch.object(subject, "resolved", side_effect=[HEAD_SHA, BASE_SHA]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                subject.main()

            argument_lists = [call.args[0] for call in run_git.call_args_list]
            resolved_destination = str(destination.resolve())
            self.assertIn(
                [
                    "-C",
                    resolved_destination,
                    "remote",
                    "add",
                    "base",
                    "https://github.com/base/project.git",
                ],
                argument_lists,
            )
            self.assertIn(
                [
                    "-C",
                    resolved_destination,
                    "remote",
                    "add",
                    "head",
                    "https://github.com/fork/project.git",
                ],
                argument_lists,
            )
            checkout = argument_lists[-1]
            self.assertIn("filter.lfs.smudge=", checkout)
            self.assertIn("filter.lfs.process=", checkout)
            self.assertIn("filter.lfs.required=false", checkout)

    def test_failed_acquisition_removes_destination_for_retry(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            destination = Path(temporary_directory) / "repo"
            for _ in range(2):
                with (
                    mock.patch.object(sys, "argv", self.arguments(destination)),
                    mock.patch.object(
                        subject,
                        "run_git",
                        side_effect=[None, None, None, RuntimeError("fetch failed")],
                    ),
                    self.assertRaisesRegex(SystemExit, "partial repository removed"),
                ):
                    subject.main()
                self.assertFalse(destination.exists())

    def test_byte_quota_terminates_git_process(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            binary_directory = root / "bin"
            repository = root / "repo"
            binary_directory.mkdir()
            repository.mkdir()
            fake_git = binary_directory / "git"
            fake_git.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys, time\n"
                "pathlib.Path(sys.argv[2], 'oversized').write_bytes(b'x' * 4096)\n"
                "time.sleep(5)\n",
                encoding="utf-8",
            )
            fake_git.chmod(0o755)
            environment = subject.git_environment(None)
            environment["PATH"] = f"{binary_directory}{os.pathsep}{environment['PATH']}"

            with self.assertRaisesRegex(RuntimeError, "exceeded byte limit"):
                subject.run_git(
                    ["-C", str(repository), "fetch"],
                    time.monotonic() + 3,
                    environment=environment,
                    quota_root=repository,
                    max_bytes=1024,
                )


if __name__ == "__main__":
    unittest.main()
