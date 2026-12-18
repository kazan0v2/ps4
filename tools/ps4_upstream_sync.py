#!/usr/bin/env python3
"""Monitor upstream PS4 host sources and open a reviewable update PR.

This intentionally does not auto-merge exploit/runtime code into the live host.
It mirrors the AGPL-licensed X-F1REBALL host source for review, tracks upstream
commit/file changes for GamerHack, and monitors official PS4Debug firmware
compatibility.  A human review is required before importing changed runtimes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SYNC_DIR = ROOT / ".upstream-sync"
STATE_PATH = SYNC_DIR / "state.json"
REPORT_PATH = ROOT / "UPSTREAM_SYNC_REPORT.md"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")

SOURCES = [
    ("x-f1reball-ps4-jb", "X-F1REBALL-X", "ps4-jb", True),
    ("gamerhack-github-io", "GamerHack", "GamerHack.github.io", False),
    ("goldhen-ps4debug", "GoldHEN", "ps4debug", False),
]
FW_RE = re.compile(r"(?<!\d)(?:[5-9]\.\d{2}|1[0-4]\.\d{2}|[5-9]\.XX|1[0-4]\.XX)(?![\w])", re.I)
PATH_FW_RE = re.compile(r"(?:^|/)(\d{3,4})(?:/|\.|$)")


def api_json(url: str) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "KAZANOVA-PS4-Upstream-Watcher",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as response:
        return json.loads(response.read().decode("utf-8"))


def get_readme(owner: str, repo: str, branch: str) -> str:
    url = f"{API}/repos/{owner}/{repo}/readme?ref={urllib.parse.quote(branch)}"
    try:
        data = api_json(url)
        content = base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
        return content
    except Exception:
        return ""


def normalize_fw(raw: str) -> str:
    raw = raw.upper()
    m = re.fullmatch(r"(\d)(\d{2})", raw)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    m = re.fullmatch(r"(\d{2})(\d{2})", raw)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    return raw


def extract_versions(text: str) -> list[str]:
    vals = {v.upper() for v in FW_RE.findall(text or "")}
    return sorted(vals, key=lambda v: (float(v) if "." in v and "X" not in v else 999.0, v))


def get_changed_files(owner: str, repo: str, old_sha: str | None, new_sha: str) -> list[dict[str, str]]:
    if not old_sha or old_sha == new_sha:
        return []
    url = f"{API}/repos/{owner}/{repo}/compare/{old_sha}...{new_sha}"
    try:
        payload = api_json(url)
        return [
            {
                "filename": str(item.get("filename", "")),
                "status": str(item.get("status", "modified")),
            }
            for item in payload.get("files", [])
        ]
    except Exception as exc:
        return [{"filename": f"[compare unavailable: {exc}]", "status": "unknown"}]


def versions_in_paths(files: list[dict[str, str]]) -> list[str]:
    result: set[str] = set()
    for item in files:
        path = item.get("filename", "")
        for match in PATH_FW_RE.finditer(path):
            fw = normalize_fw(match.group(1))
            if re.fullmatch(r"(?:[5-9]|1[0-4])\.\d{2}", fw):
                result.add(fw)
        for fw in FW_RE.findall(path):
            result.add(fw.upper())
    return sorted(result)


def mirror_xfireball_host(owner: str, repo: str, branch: str, commit: str) -> str:
    """Mirror the upstream host source under a review-only staging directory."""
    import shutil
    import subprocess
    import tempfile

    destination = SYNC_DIR / "snapshots" / "x-f1reball-ps4-jb"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ps4-upstream-") as tmp:
        clone_dir = Path(tmp) / "repo"
        subprocess.run(
            ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
             f"https://github.com/{owner}/{repo}.git", str(clone_dir)],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        subprocess.run(
            ["git", "-C", str(clone_dir), "sparse-checkout", "set", "host"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        actual = subprocess.check_output(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"], text=True
        ).strip()
        if actual != commit:
            raise RuntimeError(f"Upstream changed during snapshot: expected {commit}, got {actual}")
        staged = Path(tmp) / "staged"
        staged.mkdir()
        for name in ("README.md", "LICENSE", "host"):
            source = clone_dir / name
            if source.is_dir():
                shutil.copytree(source, staged / name)
            elif source.is_file():
                shutil.copy2(source, staged / name)
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(staged, destination)
    return str(destination.relative_to(ROOT))


def main() -> int:
    SYNC_DIR.mkdir(parents=True, exist_ok=True)
    old_state: dict[str, Any] = {}
    if STATE_PATH.exists():
        try:
            old_state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            old_state = {}

    new_state: dict[str, Any] = {"schema": 1, "sources": {}}
    report_rows: list[str] = []
    any_update = False

    for key, owner, repo, mirror_code in SOURCES:
        info = api_json(f"{API}/repos/{owner}/{repo}")
        branch = info.get("default_branch") or ("master" if owner == "X-F1REBALL-X" else "main")
        commit_data = api_json(f"{API}/repos/{owner}/{repo}/commits/{urllib.parse.quote(branch)}")
        sha = commit_data.get("sha", "")
        if not sha:
            raise RuntimeError(f"Could not resolve latest commit for {owner}/{repo}")
        readme = get_readme(owner, repo, branch)
        versions = extract_versions(readme)
        previous = old_state.get("sources", {}).get(key, {})
        old_sha = previous.get("commit")
        changed_files = get_changed_files(owner, repo, old_sha, sha)
        changed_versions = versions_in_paths(changed_files)
        changed = sha != old_sha
        if changed:
            any_update = True

        snapshot = None
        if mirror_code:
            existing_snapshot = SYNC_DIR / "snapshots" / "x-f1reball-ps4-jb"
            if old_sha == sha and existing_snapshot.exists():
                snapshot = str(existing_snapshot.relative_to(ROOT))
            else:
                snapshot = mirror_xfireball_host(owner, repo, branch, sha)

        source_state: dict[str, Any] = {
            "repository": f"{owner}/{repo}",
            "branch": branch,
            "commit": sha,
            "commit_url": commit_data.get("html_url", f"https://github.com/{owner}/{repo}/commit/{sha}"),
            "pushed_at": info.get("pushed_at"),
            "firmware_mentions_in_readme": versions,
            "changed_files": changed_files[:150],
            "changed_firmware_paths": changed_versions,
            "changed_since_last_sync": changed,
        }
        if snapshot:
            source_state["review_snapshot"] = snapshot
        new_state["sources"][key] = source_state

        status = "تحديث جديد" if changed and old_sha else ("خط أساس أولي" if not old_sha else "لا توجد تغييرات")
        report_rows.append(f"### {owner}/{repo}\n")
        report_rows.append(f"- الحالة: **{status}**\n")
        report_rows.append(f"- الفرع: `{branch}`\n")
        report_rows.append(f"- آخر Commit: [`{sha[:12]}`]({source_state['commit_url']})\n")
        report_rows.append(f"- إصدارات Firmware المذكورة في README: {', '.join('`'+v+'`' for v in versions) if versions else 'لم تُستخرج أرقام واضحة'}\n")
        if changed_files:
            report_rows.append("- الملفات المتغيرة منذ آخر مزامنة:\n")
            for item in changed_files[:60]:
                report_rows.append(f"  - `{item['status']}` — `{item['filename']}`\n")
            if len(changed_files) > 60:
                report_rows.append(f"  - … و{len(changed_files) - 60} ملفًا آخر.\n")
        elif old_sha:
            report_rows.append("- لا توجد ملفات متغيرة منذ آخر مزامنة.\n")
        if snapshot:
            report_rows.append(f"- نسخة المصدر المرخصة للمراجعة داخل المشروع: `{snapshot}/` (مع ملف LICENSE الأصلي).\n")
        elif owner == "GamerHack":
            report_rows.append("- لم تُنسخ ملفات المصدر تلقائيًا: المستودع لا يتضمن ملف ترخيص واضحًا في الجذر؛ تتم مراقبة التغييرات فقط إلى أن تتأكد صلاحية إعادة التوزيع.\n")
        report_rows.append("\n")

    # Monitor the official PS4Debug support list and latest release metadata.
    ps4debug = new_state["sources"].get("goldhen-ps4debug", {})
    dbg_readme = get_readme("GoldHEN", "ps4debug", ps4debug.get("branch", "main"))
    release: dict[str, Any] = {}
    try:
        release = api_json(f"{API}/repos/GoldHEN/ps4debug/releases/latest")
    except Exception:
        release = {}
    release_body = release.get("body", "") or ""
    release_tag = release.get("tag_name") or "غير متاح"
    release_url = release.get("html_url") or "https://github.com/GoldHEN/ps4debug/releases"
    def read_supported_firmware_list(text: str) -> list[str]:
        """Read the firmware list under the README's explicit support heading."""
        lines = (text or "").splitlines()
        for index, line in enumerate(lines):
            if "firmware supported" in line.lower():
                section: list[str] = []
                for candidate in lines[index + 1:index + 25]:
                    stripped = candidate.strip()
                    if not stripped:
                        if section:
                            break
                        continue
                    if stripped.startswith("##") or stripped.startswith("###"):
                        break
                    if "rest mode" in stripped.lower() or "console scanner" in stripped.lower():
                        break
                    section.append(stripped)
                return extract_versions("\n".join(section))
        return []

    debug_versions = read_supported_firmware_list(dbg_readme)
    # A release changelog can add explicit support before the README is updated.
    for line in release_body.splitlines():
        if "14.04" in line and re.search(r"support|supported|firmware", line, re.I) \
                and not re.search(r"not supported|unsupported|no support", line, re.I):
            debug_versions.append("14.04")
    debug_versions = sorted(set(debug_versions))
    debug_1404 = "14.04" in debug_versions
    prior_dbg = old_state.get("sources", {}).get("goldhen-ps4debug", {})
    prev_release = prior_dbg.get("latest_release")
    release_changed = release_tag != prev_release
    if release_changed:
        any_update = True
    ps4debug.update({
        "latest_release": release_tag,
        "release_url": release_url,
        "supported_firmware_mentions": debug_versions,
        "supports_14_04_explicitly": debug_1404,
        "release_changed_since_last_sync": release_changed,
    })
    new_state["sources"]["goldhen-ps4debug"] = ps4debug

    report_rows.append("### GoldHEN/ps4debug\n")
    report_rows.append(f"- أحدث إصدار: [`{release_tag}`]({release_url})\n")
    report_rows.append(f"- إصدارات Firmware المذكورة في README/Release: {', '.join('`'+v+'`' for v in debug_versions) if debug_versions else 'غير محددة'}\n")
    report_rows.append(f"- دعم 14.04 معلن صراحةً: **{'نعم' if debug_1404 else 'لا'}**\n\n")

    report = "# تقرير مزامنة مصادر PS4\n\n"
    report += "يتم فحص المصادر دوريًا بواسطة GitHub Actions. هذا التقرير لا يثبت توافق أي Payload على جهاز فعلي.\n\n"
    report += "## المصادر\n\n" + "".join(report_rows)
    report += "## سياسة الدمج\n\n"
    report += "- تُفتح Pull Request عند تغير Commit أو إصدار PS4Debug.\n"
    report += "- لا تُدمج ملفات استغلال أو Payload جديدة مباشرةً في مسار التشغيل؛ يجب مراجعتها واختبارها أولًا.\n"
    report += "- تتم مزامنة كود X-F1REBALL المرخص (AGPL-3.0) إلى مجلد مراجعة منفصل، ولا يستبدل ملفات KAZANOVA الحية.\n"
    report += "- تتم مراقبة GamerHack دون نسخ كوده آليًا لأن المستودع الذي فُحص لا يضع ترخيصًا واضحًا في الجذر.\n"
    report += "- لا يتم إرسال PS4Debug على 14.04 ما لم يعلن مشروع GoldHEN/ps4debug دعم هذا الإصدار صراحةً ويتوفر مسار تحميل متوافق ومختبر.\n"

    previous_compact = json.dumps(old_state, sort_keys=True, ensure_ascii=False)
    current_compact = json.dumps(new_state, sort_keys=True, ensure_ascii=False)
    state_changed = previous_compact != current_compact
    if state_changed or not REPORT_PATH.exists():
        STATE_PATH.write_text(json.dumps(new_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        REPORT_PATH.write_text(report, encoding="utf-8")
        any_update = True

    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a", encoding="utf-8") as handle:
            handle.write(f"changed={'true' if any_update else 'false'}\n")
    print("Upstream scan completed.")
    print(f"Changed: {any_update}")
    print(f"PS4Debug 14.04 support explicitly listed: {debug_1404}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except urllib.error.HTTPError as exc:
        print(f"GitHub API error: HTTP {exc.code} {exc.reason}", file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:
        print(f"Upstream sync failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
