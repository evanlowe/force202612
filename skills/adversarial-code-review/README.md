# Adversarial Code Review Skill

A GitLab MR URL is the only required user input. The skill orchestrates evidence collection, specialist review, independent adversarial challenge, adjudication, and a traceable report.

## Install

Copy `adversarial-code-review/` into the AgentKit/OpenClaw skills directory and register it using the platform's normal skill discovery mechanism.

## Configure

Provide a GitLab integration with read access to:
- merge requests and diffs;
- repository files at a specified commit;
- commit metadata and changed paths;
- optionally pipelines and job/test results.

Keep write access disabled unless a separately governed publishing workflow is enabled.

## Invoke

`Review this PR: https://gitlab.example.com/group/project/-/merge_requests/123`

## Required orchestration

The host harness must provide:
- GitLab MR/diff/repository retrieval;
- isolated specialist reviewer execution;
- an independent challenger execution context;
- persistent state keyed by project, MR IID, and head SHA;
- optional test/static-analysis execution;
- optional GitLab comment publication behind approval.

This package defines the skill contract and schemas. It does not embed GitLab credentials or assume a particular connector/API implementation.
