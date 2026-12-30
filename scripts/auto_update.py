#!/usr/bin/env python3
"""Adapt this cpr-jzjc fork to the latest zyycn/codex-proxy-rs release
on the RC channel (prereleases included; user updates host via RC).

Same scheme as the rs-quota-manager / rs-reauth-manager forks: check the
newest upstream host release against the range declared in plugin.json
("engines"). If the upstream version falls outside the range (or --force
is given), this script:

  * points the gateway-plugin-sdk git dependency at the upstream tag commit
  * rewrites the host range in upstream cpr-jzjc style
    (">=M.m.0-rc.0, <M.(m+1).0" -- rc-inclusive lower bound like upstream,
    minor-line upper bound so host patch releases do not force a re-release)
  * bumps the plugin patch version in plugin.json, backend/Cargo.toml and
    frontend/package.json (upstream build.yml asserts all three match)
  * generates docs/releases/v<new_version>.md if missing (upstream
    build.yml refuses to release a tag without release notes)

Upstream-plugin sync (merging Victor-Tau/cpr-jzjc main) is handled by the
workflow before this script runs, not here.

Prints `key=value` lines suitable for $GITHUB_OUTPUT:
  changed, new_version, current_version, upstream_version, upstream_sha

--dry-run prints what would change without writing any file.
Stdlib only.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "zyycn/codex-proxy-rs"
API = "https://api.github.com"


def api(path):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def api_exists(path):
    try:
        api(path)
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def release_stuck(current_version):
    """True if this fork tagged v<current> but never published a release
    (e.g. the build failed after tagging). Re-adapting bumps the patch
    version and retries the release instead of staying stuck forever."""
    repo = os.environ.get("GITHUB_REPOSITORY", "chuanshuojibi/cpr-jzjc")
    if api_exists(f"/repos/{repo}/releases/tags/v{current_version}"):
        return False
    return api_exists(f"/repos/{repo}/git/ref/tags/v{current_version}")


def parse_ver(text):
    base, _, pre = text.strip().lstrip("v").split("+")[0].partition("-")
    # Numeric prerelease identifiers precede text. Stable sorts last.
    identifiers = tuple((0, int(x)) if x.isdigit() else (1, x) for x in pre.split("."))
    return (*map(int, base.split(".")), not pre, identifiers)


def satisfies(version, range_expr):
    # Rust semver admits prereleases only for an explicitly named core.
    eligible = version[3]
    for part in range_expr.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"(>=|<=|>|<|=)?\s*(.+)", part)
        op, target = m.group(1) or "=", parse_ver(m.group(2))
        eligible |= not target[3] and version[:3] == target[:3]
        if op == ">=" and not version >= target:
            return False
        if op == "<=" and not version <= target:
            return False
        if op == ">" and not version > target:
            return False
        if op == "<" and not version < target:
            return False
        if op == "=" and not version == target:
            return False
    return eligible


def resolve_tag_commit(tag):
    ref = api(f"/repos/{UPSTREAM}/git/ref/tags/{tag}")
    obj = ref["object"]
    if obj["type"] == "tag":
        obj = api(f"/repos/{UPSTREAM}/git/tags/{obj['sha']}")["object"]
    assert obj["type"] == "commit", f"tag {tag} does not resolve to a commit"
    return obj["sha"]


def sub_once(path, pattern, repl, dry_run, flags=0):
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(pattern, repl, text, count=1, flags=flags)
    assert n == 1, f"pattern not found in {path}: {pattern}"
    if new != text and not dry_run:
        path.write_text(new, encoding="utf-8")


def check_three_versions(manifest_version):
    """Upstream build.yml asserts plugin.json == frontend/package.json ==
    backend/Cargo.toml; fail early with a clear message instead."""
    pkg = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    cargo_text = (ROOT / "backend" / "Cargo.toml").read_text(encoding="utf-8")
    cargo_version = re.search(r'(?m)^version = "([^"]+)"', cargo_text).group(1)
    versions = {manifest_version, pkg["version"], cargo_version}
    assert len(versions) == 1, (
        f"version mismatch: plugin.json={manifest_version} "
        f"frontend/package.json={pkg['version']} backend/Cargo.toml={cargo_version}"
    )


def write_release_notes(new_version, upstream_version, new_range, sha, dry_run):
    notes = ROOT / "docs" / "releases" / f"v{new_version}.md"
    if notes.exists():
        return
    body = f"""# v{new_version} 账号降智检测适配 CPR {upstream_version}

本版由 fork 自动更新流程生成：跟随上游 Victor-Tau/cpr-jzjc，并适配宿主 codex-proxy-rs {upstream_version}。保留本分支的运维摘要与重登通知。

## 宿主兼容性

- 清单范围为 `{new_range}`。SDK 和官方打包工具固定到 [CPR v{upstream_version}](https://github.com/zyycn/codex-proxy-rs/releases/tag/v{upstream_version})（commit `{sha[:12]}`）。

## 安装与切换

上传对应架构的安装包并切换现有实例即可保留配置、计划、历史和指纹库。

| 平台 | 安装包 |
| --- | --- |
| Linux x86_64 | `personal.modeltrace-health-{new_version}-x86_64-unknown-linux-gnu.tar.gz` |
| Linux ARM64 | `personal.modeltrace-health-{new_version}-aarch64-unknown-linux-gnu.tar.gz` |
"""
    if not dry_run:
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text(body, encoding="utf-8")


def ensure_fork_release_notes(version, host_version, range_expr, dry_run):
    """When this fork ships an upstream version adapted to a different
    (stable) host line, upstream release notes claim the upstream host
    range and single-arch packaging. Prepend a fork banner so the
    published notes describe this fork's build. Idempotent."""
    notes = ROOT / "docs" / "releases" / f"v{version}.md"
    if not notes.exists():
        return
    text = notes.read_text(encoding="utf-8")
    if "fork 适配说明" in text:
        return
    banner = (
        f"> **fork 适配说明**：本安装包由 chuanshuojibi/cpr-jzjc fork 发布，"
        f"代码与上游 Victor-Tau/cpr-jzjc v{version} 一致，适配宿主 "
        f"codex-proxy-rs {host_version}（清单范围 `{range_expr}`），"
        f"提供 Linux x86_64 与 ARM64 双架构。下文为上游原始发布说明，"
        f"其中宿主版本与架构描述以上游发布为准、与本 fork 不同。\n\n"
    )
    if not dry_run:
        notes.write_text(banner + text, encoding="utf-8")


def upstream_plugin_version():
    """Latest Victor-Tau/cpr-jzjc version, or None if unavailable.
    Used so a host-adaptation patch bump never lands on a version
    upstream has already released (which would collide on sync)."""
    try:
        data = api("/repos/Victor-Tau/cpr-jzjc/contents/plugin.json")
        import base64
        manifest = json.loads(base64.b64decode(data["content"]))
        return parse_ver(manifest["version"])[:3]
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="adapt even if upstream is within range")
    ap.add_argument("--dry-run", action="store_true", help="print planned changes, write nothing")
    args = ap.parse_args()

    # RC channel: follow the highest host version including prereleases
    # (e.g. 3.66.0-rc.4 ahead of stable 3.65.0). When 3.66.0 stable
    # ships it outranks its RCs and becomes the target automatically;
    # the engines range (>=M.m.0-rc.0, <M.(m+1).0) already accepts it,
    # so no re-release is forced by the stable transition itself.
    releases = api(f"/repos/{UPSTREAM}/releases?per_page=30")
    def host_key(r):
        base = parse_ver(r["tag_name"])
        return (base, 0 if r["prerelease"] else 1)
    latest = max(releases, key=host_key)
    tag = latest["tag_name"]
    upstream_version = tag.lstrip("v")
    upstream = parse_ver(upstream_version)

    manifest_path = ROOT / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    current_range = manifest["engines"]["codex-proxy-rs"]
    current_version = manifest["version"]
    check_three_versions(current_version)

    # Follow the RC channel host release (see above): adapt whenever
    # the newest host (RC or stable) falls outside the declared range.
    if satisfies(upstream, current_range) and not args.force and not release_stuck(current_version):
        ensure_fork_release_notes(current_version, upstream_version, current_range, args.dry_run)
        print("changed=false")
        print(f"current_version={current_version}")
        print(f"new_version={current_version}")
        print(f"upstream_version={upstream_version}")
        return

    sha = resolve_tag_commit(tag)
    major, minor = upstream[0], upstream[1]
    if satisfies(upstream, current_range):
        new_range = current_range
    else:
        floor = ".".join(map(str, upstream[:3]))
        suffix = "" if upstream[3] else "-rc.0"
        new_range = f">={floor}{suffix}, <{major}.{minor + 1}.0"
    if not satisfies(upstream, new_range):
        raise ValueError(f"{new_range} excludes {upstream_version}")
    parts = [int(p) for p in current_version.split(".")]
    parts[-1] += 1
    # Never bump onto a version upstream already released: the next
    # upstream sync would conflict on every version line. Skip ahead.
    upstream_plugin = upstream_plugin_version()
    if upstream_plugin and tuple(parts) <= upstream_plugin:
        parts = list(upstream_plugin)
        parts[-1] += 1
    new_version = ".".join(str(p) for p in parts)

    # plugin.json: version + host range
    sub_once(manifest_path, r'"version"\s*:\s*"[^"]+"', f'"version": "{new_version}"', args.dry_run)
    sub_once(manifest_path, r'"codex-proxy-rs"\s*:\s*"[^"]+"', f'"codex-proxy-rs": "{new_range}"', args.dry_run)

    # backend/Cargo.toml: package version + SDK revision
    cargo = ROOT / "backend" / "Cargo.toml"
    sub_once(cargo, r'(?m)^version = "[^"]+"', f'version = "{new_version}"', args.dry_run)
    sub_once(cargo, r'(gateway-plugin-sdk[^\n]*?rev = ")[0-9a-f]{40}(")', rf"\g<1>{sha}\g<2>", args.dry_run)

    # frontend/package.json: version (required, build.yml asserts equality)
    pkg = ROOT / "frontend" / "package.json"
    sub_once(pkg, r'"version"\s*:\s*"[^"]+"', f'"version": "{new_version}"', args.dry_run)

    write_release_notes(new_version, upstream_version, new_range, sha, args.dry_run)

    print("changed=true")
    print(f"current_version={current_version}")
    print(f"new_version={new_version}")
    print(f"upstream_version={upstream_version}")
    print(f"upstream_sha={sha}")
    if args.dry_run:
        print(f"dry_run_range={new_range}", file=sys.stderr)


if __name__ == "__main__":
    main()
