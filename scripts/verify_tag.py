"""Checks that a release runs on a signed, annotated tag of a commit on the default branch.

Runs before anything is published, through the GitHub REST API:
- refs/tags/v<version> must point to an annotated tag object (a lightweight tag carries no signature);
- GitHub must report the tag's signature as verified;
- the tag must point to the commit the run built (GITHUB_SHA), so it was not moved after the build;
- that commit must be on the default branch;
- an active ruleset must stop every change and the removal of the tag, so that it is the same one until the release is
  published, and when a run is started again. Who may bypass a ruleset is not visible to the run;
- after all that, the tag must still be the one that was checked: a read that is tried again can take minutes.

Environment:
  GITHUB_REPOSITORY  owner/name
  GITHUB_REF         refs/tags/v<version>
  GITHUB_SHA         the commit the run built
  GITHUB_TOKEN       optional, token for the API (read access is enough)
  EXPECTED_VERSION   optional; when set, the tag must be v<EXPECTED_VERSION>
  GITHUB_API_URL     optional, default https://api.github.com
Exit code 1 when a check fails.
"""

from __future__ import annotations

import fnmatch
import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import http_retry

Fetch = Callable[[str], Any]
TAG_PREFIX = "refs/tags/"
ON_DEFAULT_BRANCH = ("identical", "behind")
# The rules of a ruleset that together keep a tag as it is, and what each one stops.
KEEPING_RULES = {"deletion": "deleting", "update": "moving"}


def api_fetcher(api_url: str, token: str) -> Fetch:
    def fetch(path: str) -> Any:
        request = urllib.request.Request(api_url.rstrip("/") + path)
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            return json.loads(http_retry.read(request))
        except urllib.error.HTTPError as error:
            raise ValueError(f"GitHub API {path} returned HTTP {error.code}") from error

    return fetch


def tag_name(ref: str, expected_version: str) -> str:
    if not ref.startswith(TAG_PREFIX):
        raise ValueError(f"A release must run on a tag, got ref {ref!r}")
    tag = ref[len(TAG_PREFIX):]
    if not tag.startswith("v"):
        raise ValueError(f"Release tags start with 'v', got {tag!r}")
    if expected_version and tag != f"v{expected_version}":
        raise ValueError(f"Tag {tag} does not match the built version {expected_version}")
    return tag


def _matches(ref: str, patterns: list[str]) -> bool:
    """Whether a pattern of a ruleset names the ref. A * stands for a part between two slashes, as on GitHub."""
    parts = ref.split("/")
    return any(pattern == "~ALL" or (len(names := pattern.split("/")) == len(parts) and all(map(fnmatch.fnmatchcase, parts, names)))
               for pattern in patterns)


def keeping_rulesets(repo: str, ref: str, fetch: Fetch) -> list[str]:
    """The names of the active rulesets that together stop a change and the removal of a tag; those after them are not read."""
    names = []
    missing = dict(KEEPING_RULES)
    for listed in fetch(f"/repos/{repo}/rulesets?targets=tag&per_page=100"):
        if not missing:
            break
        if listed["target"] != "tag" or listed["enforcement"] != "active":
            continue
        ruleset = fetch(f"/repos/{repo}/rulesets/{listed['id']}")
        tags = ruleset["conditions"]["ref_name"]
        rules = [rule["type"] for rule in ruleset["rules"] if rule["type"] in missing]
        if rules and _matches(ref, tags["include"]) and not _matches(ref, tags["exclude"]):
            names.append(listed["name"])
            for rule in rules:
                missing.pop(rule, None)
    if missing:
        raise ValueError(f"No active ruleset of {repo} stops {' and '.join(missing.values())} {ref[len(TAG_PREFIX):]}, so the "
                         "release could get another commit than its packages. Add one for the tags v*")
    return names


def check(repo: str, ref: str, sha: str, expected_version: str, fetch: Fetch) -> list[str]:
    tag = tag_name(ref, expected_version)
    quoted = urllib.parse.quote(tag, safe="")
    ref_path = f"/repos/{repo}/git/ref/tags/{quoted}"
    target = fetch(ref_path)["object"]
    if target["type"] != "tag":
        raise ValueError(f"{tag} is a lightweight tag; release tags must be annotated and signed (git tag -s)")

    tag_object = fetch(f"/repos/{repo}/git/tags/{target['sha']}")
    verification = tag_object.get("verification") or {}
    if not verification.get("verified"):
        raise ValueError(f"GitHub does not verify the signature of {tag} (reason: {verification.get('reason')})")
    if tag_object["object"]["type"] != "commit":
        raise ValueError(f"{tag} points to a {tag_object['object']['type']}, not to a commit")
    commit = tag_object["object"]["sha"]
    if sha not in (commit, target["sha"]):
        raise ValueError(f"{tag} now points to {commit}, but this run built {sha}")

    default_branch = fetch(f"/repos/{repo}")["default_branch"]
    status = fetch(f"/repos/{repo}/compare/{urllib.parse.quote(default_branch, safe='')}...{commit}")["status"]
    if status not in ON_DEFAULT_BRANCH:
        raise ValueError(f"{tag} points to {commit}, which is not on {default_branch} (compare status: {status})")
    rulesets = keeping_rulesets(repo, ref, fetch)
    if fetch(ref_path)["object"]["sha"] != target["sha"]:
        raise ValueError(f"{tag} was moved during this check")

    tagger = tag_object.get("tagger") or {}
    return [
        f"{tag}: annotated tag, signature verified ({verification.get('reason')})",
        f"tagger: {tagger.get('name')} at {tagger.get('date')}",
        f"commit {commit} is on {default_branch}",
        f"kept as it is by: {', '.join(rulesets)}",
    ]


def main(fetch: Fetch | None = None) -> int:
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        ref = os.environ["GITHUB_REF"]
        sha = os.environ["GITHUB_SHA"]
        if fetch is None:
            fetch = api_fetcher(os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                                os.environ.get("GITHUB_TOKEN", ""))
        lines = check(repo, ref, sha, os.environ.get("EXPECTED_VERSION", ""), fetch)
    except (KeyError, OSError, ValueError, http.client.HTTPException) as error:
        print(f"::error::{error}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
