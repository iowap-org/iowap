#!/usr/bin/env python3
"""Drift alarm for the iowap suite (T-279).

Checks pinned versions across the iowap repos against the newest versions
published upstream. Alarm-only: this script never bumps or fixes anything.

All repositories are read live from the GitHub API - local clones are never
consulted, because they go stale (suite review V-10 lesson).

Checks (mirrored by .github/workflows/drift-alarm.yml):
  ha-vendor      vendored iowap-node wheel in iowap-ha vs newest wheel-v* tag
                 of iowap-node (alarm when >= 2 releases behind)
  manifest       iowap-hermes-integration: dashboard/manifest.json version vs
                 plugin.yaml version (alarm on any drift)
  docker-gitlink iowap-docker: universal-node/mcp gitlink vs newest bridge-v*
                 tag of iowap-universal-node (the repo the submodule points
                 at; alarm when >= 1 release behind)
  compose-digest :latest image refs in the iowap-universal-node bridge
                 compose (info-level alarm, not a blocker)

Exit codes:
  0  no blocker alarm (info-level alarms do not fail the run)
  1  at least one blocker alarm
  2  operational error (GitHub API unreachable / unexpected response)

Optional auth: set GH_TOKEN / GITHUB_TOKEN to raise the API rate limit
(not required - all checked repos are public).
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Callable

API_BASE = "https://api.github.com"
ORG = "iowap-org"

HA_REPO = "iowap-ha"
NODE_REPO = "iowap-node"
HERMES_INTEGRATION_REPO = "iowap-hermes-integration"
DOCKER_REPO = "iowap-docker"
UNIVERSAL_NODE_REPO = "iowap-universal-node"
# NOTE: the card says "(iowap-bridge-daemon)" as tag source, but bridge-v* tags
# live in iowap-universal-node, the repo the docker submodule points at.
# iowap-bridge-daemon is private and only carries v0.x.y tags (review Q4).

DOCKER_SUBMODULE_PATH = "universal-node/mcp"
COMPOSE_PATH = "bridge/internal/bootstrap/docker-compose.universal-node.yml"
MANIFEST_PATH = "dashboard/manifest.json"
PLUGIN_MANIFEST_PATH = "plugin.yaml"

WHEEL_TAG_RE = re.compile(r"^wheel-v(\d+(?:\.\d+)+)$")
BRIDGE_TAG_RE = re.compile(r"^bridge-v(\d+(?:\.\d+)+)$")
VENDORED_WHEEL_RE = re.compile(r"^iowap_node-(\d+(?:\.\d+)+)-py3-none-any\.whl$")


class CheckError(Exception):
    """Operational problem that prevents a check from producing a verdict."""


# --------------------------------------------------------------------------
# GitHub API helpers
# --------------------------------------------------------------------------


def _auth_headers() -> dict[str, str]:
    import os

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def api(path: str, *, raw: bool = False) -> Any:
    """GET one GitHub API path. Returns parsed JSON, or str when raw=True."""
    url = path if path.startswith("http") else API_BASE + path
    headers = _auth_headers()
    if raw:
        headers["Accept"] = "application/vnd.github.raw"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode()
    except urllib.error.HTTPError as exc:
        raise CheckError(f"github api {exc.code} for {path}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise CheckError(f"github api unreachable for {path}: {exc.reason}") from exc
    return body if raw else json.loads(body)


def git_file(org: str, repo: str, path: str) -> str:
    """File content at the repo default branch (raw via Contents API)."""
    return str(api(f"/repos/{org}/{repo}/contents/{path}", raw=True))


def tags(
    org: str, repo: str, prefix: Callable[[str], re.Match[str] | None]
) -> list[dict[str, Any]]:
    """All tags matching prefix, ascending by version.

    Returns [{'name', 'version': tuple, 'sha'}]; sha is the resolved commit
    (the tags endpoint dereferences annotated tags, verified live).
    """
    result: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = api(f"/repos/{org}/{repo}/tags?per_page=100&page={page}")
        if not isinstance(payload, list):
            raise CheckError(f"{org}/{repo}: unexpected tags payload")
        for entry in payload:
            match = prefix(entry.get("name", ""))
            if match:
                result.append(
                    {
                        "name": entry["name"],
                        "version": _version_tuple(match.group(1)),
                        "sha": entry.get("commit", {}).get("sha", ""),
                    }
                )
        if len(payload) < 100:
            return sorted(result, key=lambda entry: entry["version"])
        page += 1


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def _fmt_version(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


# --------------------------------------------------------------------------
# Checks - each returns a list of alarm dicts; raises CheckError on failure
# --------------------------------------------------------------------------


def check_ha_vendor() -> list[dict[str, Any]]:
    """Vendored iowap-node wheel in iowap-ha vs newest wheel-v* release."""
    listing = api(f"/repos/{ORG}/{HA_REPO}/contents/iowap/vendor")
    wheels: list[tuple[tuple[int, ...], str]] = []
    for entry in listing:
        match = VENDORED_WHEEL_RE.match(entry.get("name", ""))
        if match:
            wheels.append((_version_tuple(match.group(1)), entry["name"]))
    if not wheels:
        return [
            _alarm(
                "ha-vendor",
                "error",
                f"no iowap_node-*.whl found under {HA_REPO}:iowap/vendor - vendored "
                "wheel moved/removed? (expecting iowap_node-<ver>-py3-none-any.whl)",
            )
        ]
    vendored_version, vendored_name = max(wheels, key=lambda item: item[0])
    wheel_tags = tags(ORG, NODE_REPO, WHEEL_TAG_RE.match)
    if not wheel_tags:
        return [
            _alarm(
                "ha-vendor",
                "error",
                "no wheel-v* tags published on iowap-node",
            )
        ]
    behind = sum(1 for entry in wheel_tags if entry["version"] > vendored_version)
    if behind >= 2:
        newest = wheel_tags[-1]["name"]
        return [
            _alarm(
                "ha-vendor",
                "error",
                f"iowap-ha vendors {vendored_name}; newest iowap-node release is "
                f"{newest} ({behind} releases behind; alarm threshold: >= 2). "
                "Fix: re-run vendor-wheel.yml or bump iowap/vendor manually.",
            )
        ]
    return []


def check_manifest() -> list[dict[str, Any]]:
    """hermes-integration dashboard/manifest.json vs plugin.yaml version."""
    raw_manifest = git_file(ORG, HERMES_INTEGRATION_REPO, MANIFEST_PATH)
    raw_plugin = git_file(ORG, HERMES_INTEGRATION_REPO, PLUGIN_MANIFEST_PATH)
    manifest_version = json.loads(raw_manifest).get("version")
    plugin_version: str | None = None
    for line in raw_plugin.splitlines():
        if line.startswith("version:"):
            # e.g. 'version: 0.6.3' or 'version: "0.6.3"'
            plugin_version = line.split(":", 1)[1].strip().strip('"').strip("'")
            break
    if not manifest_version or not plugin_version:
        return [
            _alarm(
                "manifest",
                "error",
                f"could not read both versions: {MANIFEST_PATH}={manifest_version!r}, "
                f"{PLUGIN_MANIFEST_PATH}={plugin_version!r}",
            )
        ]
    if manifest_version.strip() != plugin_version.strip():
        return [
            _alarm(
                "manifest",
                "error",
                f"hermes-integration version drift: {MANIFEST_PATH}="
                f"{manifest_version} vs {PLUGIN_MANIFEST_PATH}={plugin_version}. "
                "Fix: keep dashboard/manifest.json and plugin.yaml in sync.",
            )
        ]
    return []


def check_docker_gitlink() -> list[dict[str, Any]]:
    """docker universal-node/mcp gitlink vs newest bridge-v* tag."""
    gitlink_info = api(f"/repos/{ORG}/{DOCKER_REPO}/contents/{DOCKER_SUBMODULE_PATH}")
    gitlink_sha = gitlink_info.get("sha")
    if not gitlink_sha:
        raise CheckError(f"no submodule sha at {DOCKER_REPO}:{DOCKER_SUBMODULE_PATH}")
    bridge_tags = tags(ORG, UNIVERSAL_NODE_REPO, BRIDGE_TAG_RE.match)
    if not bridge_tags:
        return [
            _alarm(
                "docker-gitlink",
                "error",
                "no bridge-v* tags on iowap-universal-node to compare against",
            )
        ]
    newest = bridge_tags[-1]
    matched = [entry for entry in bridge_tags if entry["sha"] == gitlink_sha]
    if matched:
        pinned = matched[0]
        behind = sum(1 for entry in bridge_tags if entry["version"] > pinned["version"])
        if behind >= 1:
            return [
                _alarm(
                    "docker-gitlink",
                    "error",
                    f"iowap-docker submodule {DOCKER_SUBMODULE_PATH} pins "
                    f"{pinned['name']} but newest is {newest['name']} "
                    f"({behind} release(s) behind; alarm threshold: >= 1). "
                    "Fix: bump the submodule pointer.",
                )
            ]
        return []
    # Pointer commit is not on any bridge-v* tag - compare with newest tag.
    comparison = api(
        f"/repos/{ORG}/{UNIVERSAL_NODE_REPO}" f"/compare/{gitlink_sha}...{newest['name']}"
    )
    status = comparison.get("status")
    ahead_by = comparison.get("ahead_by", 0)
    if status == "identical":
        return []
    if status == "behind":
        # gitlink is ahead of the newest published tag - no drift yet.
        return []
    if status == "ahead":
        return [
            _alarm(
                "docker-gitlink",
                "error",
                f"iowap-docker submodule {DOCKER_SUBMODULE_PATH} pins non-tag commit "
                f"{gitlink_sha[:12]}, which is {ahead_by} commit(s) behind newest "
                f"tag {newest['name']} (alarm threshold: >= 1). Fix: bump the "
                "submodule pointer to a released tag.",
            )
        ]
    return [
        _alarm(
            "docker-gitlink",
            "error",
            f"iowap-docker submodule {DOCKER_SUBMODULE_PATH} pins non-tag commit "
            f"{gitlink_sha[:12]} that diverges from newest tag {newest['name']} "
            f"(compare status: {status}). Fix: pin to a released bridge-v* tag.",
        )
    ]


def check_compose_digest() -> list[dict[str, Any]]:
    """:latest image refs in the universal-node bridge compose (info alarm)."""
    body = git_file(ORG, UNIVERSAL_NODE_REPO, COMPOSE_PATH)
    alarms: list[dict[str, Any]] = []
    for raw_line in body.splitlines():
        stripped = raw_line.strip()
        comment = stripped.split("#", 1)[0]
        if not comment.startswith("image:"):
            continue
        image = comment[len("image:") :].strip()
        if ":latest" in image:
            alarms.append(
                _alarm(
                    "compose-digest",
                    "warning",
                    f"{UNIVERSAL_NODE_REPO}:{COMPOSE_PATH} uses mutable tag "
                    f"{image} instead of an immutable digest pin "
                    "(image@sha256:...); Build vs Runtime diverge (info "
                    "alarm - replacement is fixable, not a blocker).",
                )
            )
    return alarms


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------


def _alarm(check: str, severity: str, message: str) -> dict[str, Any]:
    return {"check": check, "severity": severity, "message": message}


CHECKS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "ha-vendor": check_ha_vendor,
    "manifest": check_manifest,
    "docker-gitlink": check_docker_gitlink,
    "compose-digest": check_compose_digest,
}


def main(argv: list[str]) -> int:
    """Run drift checks; print one OK/ALARM line per check; exit per contract."""
    names = []
    if "--check" in argv:
        idx = argv.index("--check")
        names = [argv[idx + 1]]
        argv = argv[:idx] + argv[idx + 2 :]
    requested = names or list(CHECKS)
    unknown = [name for name in requested if name not in CHECKS]
    if unknown:
        print(
            f"unknown check(s): {', '.join(unknown)}; " f"available: {', '.join(CHECKS)}",
            file=sys.stderr,
        )
        return 2

    alarms: list[dict[str, str]] = []
    op_errors: list[str] = []
    for name in requested:
        try:
            found = CHECKS[name]()
        except CheckError as error:
            alarms.append(_alarm(name, "error", f"INCOMPLETE - {error}"))
            op_errors.append(name)
            continue
        alarms.extend(found)
        if not found:
            print(f"OK    {name}: no drift")
        for alarm in found:
            line = "WARN " if alarm["severity"] == "warning" else "ALARM"
            print(f"{line} {alarm['check']}: {alarm['message']}")

    blockers = [alarm for alarm in alarms if alarm["severity"] == "error"]
    info = [alarm for alarm in alarms if alarm["severity"] == "warning"]
    summary = f"drift: {len(blockers)} blocker alarm(s), {len(info)} info alarm(s)" + (
        f", {len(op_errors)} check(s) incomplete" if op_errors else ""
    )
    print(summary, file=sys.stderr)
    if op_errors:
        return 2
    return 1 if blockers else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
