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
  GITHUB_OUTPUT      optional, receives commit=<the commit the tag points to>
Exit code 1 when a check fails.
"""

from __future__ import annotations

import fnmatch
import http.client
import json
import os
import re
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
# A pattern of a ruleset without a backslash, and with only simple characters between brackets.
PATTERN_RE = re.compile(r"(?:[^\[\]\\]|\[[!^]?[A-Za-z0-9._-]+\])*")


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
    """Whether a pattern of a ruleset names the ref, as File.fnmatch of Ruby with FNM_PATHNAME, which GitHub uses: a * stands
    for a part between two slashes, a **/ for any number of parts, also none, and both [!a] and [^a] for all but an a. A
    ValueError says that a pattern has a backslash or something else that Python reads in another way."""
    for pattern in patterns:
        if not PATTERN_RE.fullmatch(pattern):
            raise ValueError(f"The pattern {pattern} of a ruleset cannot be read here; write it without a backslash, and with "
                             "only letters, digits, a dot, a _ and a - between brackets")
    return any(pattern == "~ALL" or _parts_match(ref.split("/"), pattern.replace("[^", "[!").split("/")) for pattern in patterns)


def _parts_match(parts: list[str], names: list[str]) -> bool:
    """Whether the parts between the slashes of a ref are those that a pattern names."""
    if not parts or not names:
        return not parts and not names
    if names[0] == "**" and len(names) > 1:
        return _parts_match(parts, names[1:]) or _parts_match(parts[1:], names)
    return fnmatch.fnmatchcase(parts[0], names[0]) and _parts_match(parts[1:], names[1:])


def _names_the_tag(ruleset: dict, ref: str) -> bool:
    """Whether a ruleset is for the tag. A ValueError says that it is not clear."""
    tags = (ruleset.get("conditions") or {}).get("ref_name")
    if tags is None:
        raise ValueError(f"The ruleset {ruleset['name']} does not say which tags it is for")
    return _matches(ref, tags["include"]) and not _matches(ref, tags["exclude"])


def keeping_rulesets(repo: str, ref: str, fetch: Fetch) -> list[str]:
    """The names of the active rulesets that together stop a change and the removal of a tag; those after them are not read.
    One that cannot be read, or that is not clear, matters only when the others do not stop both: a ruleset never allows what
    another one stops."""
    names = []
    unread: list[Exception] = []
    missing = dict(KEEPING_RULES)
    for listed in fetch(f"/repos/{repo}/rulesets?targets=tag&per_page=100"):
        if not missing:
            break
        if listed["target"] != "tag" or listed["enforcement"] != "active":
            continue
        try:
            ruleset = fetch(f"/repos/{repo}/rulesets/{listed['id']}")
            rules = [rule["type"] for rule in ruleset["rules"] if rule["type"] in missing]
            keeps = rules and _names_the_tag(ruleset, ref)
        except (OSError, ValueError, http.client.HTTPException) as error:
            unread.append(error)
            continue
        if keeps:
            names.append(listed["name"])
            for rule in rules:
                missing.pop(rule, None)
    if missing and unread:
        raise unread[0]
    if missing:
        raise ValueError(f"No active ruleset of {repo} stops {' and '.join(missing.values())} {ref[len(TAG_PREFIX):]}, so the "
                         "release could get another commit than its packages. Add one for the tags v*")
    return names


def check(repo: str, ref: str, sha: str, expected_version: str, fetch: Fetch) -> tuple[str, list[str]]:
    """Checks the tag; returns the commit it points to, and what to print."""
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
    return commit, [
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
        commit, lines = check(repo, ref, sha, os.environ.get("EXPECTED_VERSION", ""), fetch)
    except (KeyError, OSError, ValueError, http.client.HTTPException) as error:
        print(f"::error::{error}")
        return 1
    for line in lines:
        print(line)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"commit={commit}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
