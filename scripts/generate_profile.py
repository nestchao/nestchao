#!/usr/bin/env python3
"""Generate the white, minimalist cards used in the profile README.

Two steps, both standard-library only:

1. fetch   - pulls live numbers from the GitHub REST API (stars, release
             downloads, commit activity, languages) and the profile view
             counter, then caches them in assets/data/profile.json. Anything
             that fails to load keeps its last known value.
2. render  - draws desktop + mobile SVG cards into assets/cards/.

Usage:
    GITHUB_TOKEN=... python scripts/generate_profile.py          # fetch + render
    python scripts/generate_profile.py --render-only              # render from cache

Without GITHUB_TOKEN the script falls back to the `gh` CLI if it is installed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONT_DIR = ROOT / "assets" / "fonts"
CARD_DIR = ROOT / "assets" / "cards"
DATA_FILE = ROOT / "assets" / "data" / "profile.json"

LOGIN = "nestchao"
VIEWS_URL = f"https://komarev.com/ghpvc/?username={LOGIN}"

# ---------------------------------------------------------------------------
# Content: edit this to change what the profile shows.
# ---------------------------------------------------------------------------

NAME = "Nest Chao"
TAGLINE = "I build local-first AI tools, vision pipelines and apps for Android & Windows."
FOCUS = ["AI SYSTEMS", "COMPUTER VISION", "ANDROID", "WINDOWS", "AUTOMATION"]

FEATURED = [
    {
        "repo": "Hotspot-Bypass-VPN-Unlimited-Hotspot",
        "slug": "hotspot",
        "title": "Hotspot Bypass VPN",
        "category": "ANDROID · WINDOWS · NETWORKING",
        "description": "Share your phone's mobile data with Windows and Android over Wi-Fi Direct. No root, low latency.",
        "tags": ["Kotlin", "Python", "SOCKS5", "tun2socks", "Wintun"],
    },
    {
        "repo": "SonicBrief",
        "slug": "sonicbrief",
        "title": "SonicBrief",
        "category": "AI · ANDROID · WINDOWS · MCP",
        "description": "Video and audio to timestamped transcripts and clean summaries. Local Whisper, no accounts, no uploads.",
        "tags": ["Kotlin", "Tauri", "faster-whisper", "MCP", "Chrome"],
    },
    {
        "repo": "redmi-pad-se-87-root",
        "slug": "redmi-root",
        "title": "Redmi Pad SE 8.7 Root",
        "category": "SECURITY RESEARCH · ANDROID KERNEL",
        "description": "Full root with the bootloader still locked on HyperOS 3 / Android 16, with a 14-chapter write-up.",
        "tags": ["C++", "C", "Kernel", "MediaTek", "KernelSU"],
    },
    {
        "repo": "Code-Context-Aggregator",
        "slug": "code-context",
        "title": "Code Context Aggregator",
        "category": "DEVELOPER TOOLS · LLM",
        "description": "Pick files from a visual tree and pack the right code context for LLMs, split by token budget.",
        "tags": ["JavaScript", "Node.js", "tiktoken", "Windows"],
    },
]

# ---------------------------------------------------------------------------
# Visual system
# ---------------------------------------------------------------------------

C = {
    "bg": "#FFFFFF",
    "border": "#E7E8EA",
    "rule": "#EEEFF1",
    "text": "#111113",
    "muted": "#5C6068",
    "dim": "#9A9EA6",
    "faint": "#F1F2F4",
    "tick": "#E2E4E7",
    "accent": "#2F6FEB",
}
GRAYS = ["#111113", "#5C6068", "#9A9EA6", "#C8CBD0", "#E3E5E8"]


def _font(name: str) -> str:
    return base64.b64encode((FONT_DIR / name).read_bytes()).decode("ascii")


FONT_CSS = f"""
@font-face {{
  font-family: 'Space Grotesk';
  src: url(data:font/woff2;base64,{_font('space-grotesk-latin.woff2')}) format('woff2');
  font-weight: 300 700;
}}
@font-face {{
  font-family: 'JetBrains Mono';
  src: url(data:font/woff2;base64,{_font('jetbrains-mono-latin.woff2')}) format('woff2');
  font-weight: 400 800;
}}
.s {{ font-family: 'Space Grotesk', 'Segoe UI', Helvetica, Arial, sans-serif; }}
.m {{ font-family: 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace; }}
"""


def esc(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def t(x, y, value, size, fill=C["text"], *, mono=False, weight=400, anchor="start", spacing=None) -> str:
    attrs = f'x="{x:.1f}" y="{y:.1f}" class="{"m" if mono else "s"}" font-size="{size}" font-weight="{weight}" fill="{fill}"'
    if anchor != "start":
        attrs += f' text-anchor="{anchor}"'
    if spacing is not None:
        attrs += f' letter-spacing="{spacing}"'
    return f"<text {attrs}>{esc(str(value))}</text>"


def hline(x1, x2, y, color=C["rule"]) -> str:
    return f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}"/>'


def vline(x, y1, y2, color=C["rule"]) -> str:
    return f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{color}"/>'


def icon(kind: str, x: float, y: float, size: float = 14, color: str = C["text"]) -> str:
    """Small stroke icons drawn on a 16x16 grid; (x, y) is the top-left corner."""
    paths = {
        "star": '<path d="M8 1.6l1.95 3.96 4.37.64-3.16 3.08.75 4.35L8 11.58l-3.91 2.05.75-4.35L1.68 6.2l4.37-.64z" stroke-linejoin="round"/>',
        "fork": '<circle cx="4.5" cy="3.5" r="1.7"/><circle cx="11.5" cy="3.5" r="1.7"/><circle cx="8" cy="12.5" r="1.7"/>'
        '<path d="M4.5 5.2v1.3c0 1 .8 1.8 1.8 1.8h3.4c1 0 1.8-.8 1.8-1.8V5.2M8 8.3v2.5"/>',
        "download": '<path d="M8 2v8.2M4.6 7l3.4 3.4L11.4 7M2.5 13.5h11" stroke-linecap="round" stroke-linejoin="round"/>',
        "eye": '<path d="M1.5 8s2.4-4.6 6.5-4.6S14.5 8 14.5 8s-2.4 4.6-6.5 4.6S1.5 8 1.5 8z" stroke-linejoin="round"/><circle cx="8" cy="8" r="2"/>',
    }
    scale = size / 16
    return (
        f'<g transform="translate({x:.1f} {y:.1f}) scale({scale:.3f})" fill="none" stroke="{color}" stroke-width="1.4">'
        f"{paths[kind]}</g>"
    )


def svg(width: int, height: int, title: str, desc: str, body: list[str], border: bool = True) -> str:
    frame = (
        f'<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="15.5" fill="{C["bg"]}" stroke="{C["border"]}"/>'
        if border
        else f'<rect width="{width}" height="{height}" rx="16" fill="{C["bg"]}"/>'
    )
    inner = "\n  ".join(body)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="title desc">
  <title id="title">{esc(title)}</title>
  <desc id="desc">{esc(desc)}</desc>
  <style>{FONT_CSS}</style>
  {frame}
  {inner}
</svg>
"""


def fmt(value) -> str:
    return "—" if value is None else f"{int(value):,}"


def wrap(text: str, limit: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if len(candidate) > limit and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def fit_tags(tags: list[str], limit: int) -> str:
    out = ""
    for tag in tags:
        candidate = f"{out} · {tag}" if out else tag
        if len(candidate) > limit:
            break
        out = candidate
    return out


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def api(path: str):
    """GET a GitHub REST path. Returns (status, json)."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        request = urllib.request.Request(
            f"https://api.github.com/{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "profile-readme-cards",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                body = response.read().decode("utf-8")
                return response.status, (json.loads(body) if body.strip() else None)
        except urllib.error.HTTPError as error:
            return error.code, None
        except (urllib.error.URLError, TimeoutError):
            return 0, None
    if shutil.which("gh"):
        result = subprocess.run(
            ["gh", "api", "-i", path], capture_output=True, text=True, timeout=60
        )
        parts = re.split(r"\r?\n\r?\n", result.stdout, maxsplit=1)
        head, body = parts[0], (parts[1] if len(parts) > 1 else "")
        match = re.match(r"HTTP/\S+ (\d+)", head)
        status = int(match.group(1)) if match else 0
        try:
            return status, json.loads(body) if body.strip() else None
        except json.JSONDecodeError:
            return status, None
    raise SystemExit("Set GITHUB_TOKEN (or install the gh CLI) to fetch GitHub data.")


def paged(path: str) -> list | None:
    items: list = []
    joiner = "&" if "?" in path else "?"
    for page in range(1, 20):
        status, data = api(f"{path}{joiner}per_page=100&page={page}")
        if status != 200 or not isinstance(data, list):
            return None if page == 1 else items
        items.extend(data)
        if len(data) < 100:
            break
    return items


def owned_repos() -> list[dict] | None:
    repos = paged(f"users/{LOGIN}/repos?type=owner&sort=pushed")
    if repos is None:
        # Search is a decent fallback when the user endpoint is unavailable.
        status, data = api(f"search/repositories?q=user:{LOGIN}+fork:true&per_page=100")
        repos = data.get("items") if status == 200 and data else None
    if repos is None:
        return None
    return [r for r in repos if not r.get("fork") and r["owner"]["login"].lower() == LOGIN.lower()]


def release_downloads(repo: str) -> int | None:
    releases = paged(f"repos/{LOGIN}/{repo}/releases")
    if releases is None:
        return None
    return sum(asset.get("download_count", 0) for rel in releases for asset in rel.get("assets", []))


def commit_activity(repo: str) -> list[int] | None:
    # GitHub computes these stats lazily and answers 202 until they are ready.
    for attempt in range(6):
        status, data = api(f"repos/{LOGIN}/{repo}/stats/commit_activity")
        if status == 200 and isinstance(data, list) and data:
            return [int(week["total"]) for week in data][-52:]
        if status not in (202, 200):
            return None
        time.sleep(2 + attempt * 2)
    return None


def languages(repo: str) -> list[list] | None:
    status, data = api(f"repos/{LOGIN}/{repo}/languages")
    if status != 200 or not isinstance(data, dict):
        return None
    return sorted(([k, int(v)] for k, v in data.items()), key=lambda item: -item[1])


def profile_views() -> int | None:
    request = urllib.request.Request(VIEWS_URL, headers={"User-Agent": "profile-readme-cards"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError):
        return None
    numbers = re.findall(r">\s*([\d,\.]+)\s*<", body)
    if not numbers:
        return None
    try:
        return int(numbers[-1].replace(",", "").replace(".", ""))
    except ValueError:
        return None


def load_cache() -> dict:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {}


def fetch(cache: dict) -> dict:
    data = dict(cache)
    data.setdefault("repos", {})
    data.setdefault("downloads", {})

    status, user = api(f"users/{LOGIN}")
    if status == 200 and user:
        data["followers"] = user.get("followers")

    repos = owned_repos()
    if repos is not None:
        data["public_repos"] = len(repos)
        data["stars"] = sum(int(r.get("stargazers_count", 0)) for r in repos)
        by_name = {r["name"].lower(): r for r in repos}
        for repo in repos:
            downloads = release_downloads(repo["name"])
            if downloads is not None:
                data["downloads"][repo["name"]] = downloads
            else:
                print(f"  ! releases unavailable for {repo['name']}, keeping cached value", file=sys.stderr)
    else:
        print("  ! repository list unavailable, keeping cached totals", file=sys.stderr)
        by_name = {}

    data["installs"] = sum(data["downloads"].values()) if data["downloads"] else data.get("installs")

    for item in FEATURED:
        name = item["repo"]
        entry = dict(data["repos"].get(name, {}))
        meta = by_name.get(name.lower())
        if meta is None:
            status, meta = api(f"repos/{LOGIN}/{name}")
            meta = meta if status == 200 else None
        if meta:
            entry["stars"] = int(meta.get("stargazers_count", 0))
            entry["forks"] = int(meta.get("forks_count", 0))
            entry["pushed_at"] = meta.get("pushed_at")
        if name in data["downloads"]:
            entry["installs"] = data["downloads"][name]
        else:
            downloads = release_downloads(name)
            if downloads is not None:
                entry["installs"] = downloads
        activity = commit_activity(name)
        if activity is not None:
            entry["commits"] = activity
        langs = languages(name)
        if langs is not None:
            entry["languages"] = langs
        data["repos"][name] = entry

    views = profile_views()
    if views is not None:
        data["views"] = views

    data["synced"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return data


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def synced_label(data: dict) -> str:
    raw = data.get("synced")
    if not raw:
        return ""
    return datetime.strptime(raw, "%Y-%m-%d").strftime("%d %b %Y").upper()


def header_desktop() -> str:
    W, H = 880, 210
    body = [
        f'<circle cx="44" cy="50" r="4" fill="{C["accent"]}"/>',
        t(58, 54, f"@{LOGIN}", 13, C["muted"], mono=True, spacing=0.4),
        t(40, 122, NAME, 64, weight=500, spacing=-1.6),
        t(40, 160, TAGLINE, 18.5, C["muted"]),
        t(40, 188, "  ·  ".join(FOCUS), 11, C["dim"], mono=True, spacing=1.4),
    ]
    return svg(W, H, NAME, f"{NAME}. {TAGLINE}", body, border=False)


def header_mobile() -> str:
    W = 480
    lines = wrap(TAGLINE, 40)[:3]
    fy = 172 + len(lines) * 28 + 34
    H = fy + 22 + 30
    body = [
        f'<circle cx="32" cy="48" r="4.5" fill="{C["accent"]}"/>',
        t(46, 53, f"@{LOGIN}", 15, C["muted"], mono=True),
        t(28, 128, NAME, 60, weight=500, spacing=-1.5),
    ]
    for i, line in enumerate(lines):
        body.append(t(28, 172 + i * 28, line, 20, C["muted"]))
    focus_lines = ["  ·  ".join(FOCUS[:3]), "  ·  ".join(FOCUS[3:])]
    for i, line in enumerate(focus_lines):
        body.append(t(28, fy + i * 22, line, 12.5, C["dim"], mono=True, spacing=1.1))
    return svg(W, H, NAME, f"{NAME}. {TAGLINE}", body, border=False)


def impact_metrics(data: dict) -> list[tuple[str, str, str, str]]:
    repos = data.get("public_repos")
    views = data.get("views")
    return [
        ("download", "INSTALLS", fmt(data.get("installs")), "release downloads on GitHub"),
        ("star", "STARS", fmt(data.get("stars")), f"across {repos} public repos" if repos else "across public repos"),
        ("eye", "PROFILE VIEWS", fmt(views), "visits to this profile" if views is not None else "counting starts now"),
    ]


def install_rows(data: dict, limit: int = 4) -> list[tuple[str, int]]:
    titles = {f["repo"]: f["title"] for f in FEATURED}
    ranked = sorted(((n, v) for n, v in data.get("downloads", {}).items() if v > 0), key=lambda kv: -kv[1])
    rows = [(titles.get(n, n.replace("-", " ").replace("_", " ")), v) for n, v in ranked[:limit]]
    rest = sum(v for _, v in ranked[limit:])
    if rest:
        rows.append(("Everything else", rest))
    return rows


def impact_desktop(data: dict) -> str:
    W = 880
    metrics = impact_metrics(data)
    rows = install_rows(data)
    H = 238 + max(1, len(rows)) * 26 + 20
    col = (W - 80) / 3
    body = [
        t(40, 46, "IMPACT", 11, C["muted"], mono=True, spacing=1.6),
        t(W - 40, 46, f"SYNCED {synced_label(data)}", 10.5, C["dim"], mono=True, anchor="end", spacing=1.0),
        hline(40, W - 40, 64),
    ]
    for i, (kind, label, value, caption) in enumerate(metrics):
        x = 40 + i * col + (24 if i else 0)
        body.append(icon(kind, x, 88, 14, C["text"]))
        body.append(t(x + 22, 100, label, 11, C["muted"], mono=True, spacing=1.3))
        body.append(t(x - 2, 156, value, 54, weight=300, spacing=-1.5))
        body.append(t(x, 182, caption, 12.5, C["dim"]))
        if i:
            body.append(vline(40 + i * col, 84, 186))
    body.append(hline(40, W - 40, 206))
    body.append(t(40, 236, "INSTALLS BY PROJECT", 10.5, C["dim"], mono=True, spacing=1.3))
    top = max((v for _, v in rows), default=1)
    bar_x, bar_w = 260, W - 40 - 260 - 70
    for i, (name, value) in enumerate(rows):
        y = 266 + i * 26
        body.append(t(40, y, name, 13.5, C["text"] if i == 0 else C["muted"]))
        body.append(f'<rect x="{bar_x}" y="{y - 8}" width="{bar_w}" height="6" rx="3" fill="{C["faint"]}"/>')
        w = max(3, bar_w * value / top)
        fill = C["text"] if i == 0 else GRAYS[2]
        body.append(f'<rect x="{bar_x}" y="{y - 8}" width="{w:.1f}" height="6" rx="3" fill="{fill}"/>')
        body.append(t(W - 40, y, fmt(value), 13.5, C["text"], anchor="end", weight=500))
    if not rows:
        body.append(t(40, 266, "No release downloads yet.", 13.5, C["dim"]))
    desc = "; ".join(f"{label.title()}: {value}" for _, label, value, _ in metrics)
    return svg(W, H, "Impact", desc, body)


def impact_mobile(data: dict) -> str:
    W = 480
    metrics = impact_metrics(data)
    rows = install_rows(data)
    H = 400 + max(1, len(rows)) * 44 + 16
    body = [
        t(28, 46, "IMPACT", 13, C["muted"], mono=True, spacing=1.6),
        t(W - 28, 46, synced_label(data), 12, C["dim"], mono=True, anchor="end", spacing=0.8),
        hline(28, W - 28, 66),
    ]
    for i, (kind, label, value, caption) in enumerate(metrics):
        y = 100 + i * 92
        body.append(icon(kind, 28, y - 13, 16, C["text"]))
        body.append(t(54, y, label, 13, C["muted"], mono=True, spacing=1.2))
        body.append(t(28, y + 28, caption, 15, C["dim"]))
        body.append(t(W - 28, y + 26, value, 50, anchor="end", weight=300, spacing=-1.2))
        if i < 2:
            body.append(hline(28, W - 28, y + 54))
    body.append(hline(28, W - 28, 352))
    body.append(t(28, 386, "INSTALLS BY PROJECT", 12, C["dim"], mono=True, spacing=1.2))
    top = max((v for _, v in rows), default=1)
    for i, (name, value) in enumerate(rows):
        y = 420 + i * 44
        body.append(t(28, y, name, 16, C["text"] if i == 0 else C["muted"]))
        body.append(t(W - 28, y, fmt(value), 16, anchor="end", weight=500))
        body.append(f'<rect x="28" y="{y + 10}" width="{W - 56}" height="6" rx="3" fill="{C["faint"]}"/>')
        w = max(3, (W - 56) * value / top)
        fill = C["text"] if i == 0 else GRAYS[2]
        body.append(f'<rect x="28" y="{y + 10}" width="{w:.1f}" height="6" rx="3" fill="{fill}"/>')
    desc = "; ".join(f"{label.title()}: {value}" for _, label, value, _ in metrics)
    return svg(W, H, "Impact", desc, body)


def lang_share(entry: dict, top: int = 3) -> list[tuple[str, float]]:
    langs = entry.get("languages") or []
    total = sum(size for _, size in langs) or 1
    shares = [(name, size / total * 100) for name, size in langs]
    head = [item for item in shares[:top] if item[1] >= 1]
    rest = 100 - sum(p for _, p in head)
    if rest >= 1:
        head.append(("Other", rest))
    return head


def commit_chart(values: list[int], x: float, baseline: float, width: float, height: float) -> list[str]:
    values = (values or [])[-52:]
    if not values:
        return [t(x, baseline - height / 2, "No activity data yet.", 12, C["dim"])]
    values = [0] * (52 - len(values)) + values
    step = width / 52
    bar = step * 0.62
    # A floor on the scale keeps a single commit from looking like a burst.
    peak = max(max(values), 8)
    out = [hline(x, x + width, baseline + 0.5, C["tick"])]
    for i, value in enumerate(values):
        bx = x + i * step + (step - bar) / 2
        if value <= 0:
            continue
        # Square-root scale keeps small weeks visible next to big bursts.
        h = max(2.5, height * (value / peak) ** 0.5)
        out.append(f'<rect x="{bx:.2f}" y="{baseline - h:.2f}" width="{bar:.2f}" height="{h:.2f}" rx="1" fill="{C["text"]}"/>')
    return out


def lang_bar(shares: list[tuple[str, float]], x: float, y: float, width: float, height: float = 6) -> list[str]:
    out = [
        f'<clipPath id="lb"><rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{height / 2}"/></clipPath>',
        f'<g clip-path="url(#lb)"><rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{C["faint"]}"/>',
    ]
    cursor = x
    for i, (_, share) in enumerate(shares):
        w = width * share / 100
        out.append(f'<rect x="{cursor:.2f}" y="{y}" width="{w + 0.5:.2f}" height="{height}" fill="{GRAYS[min(i, 4)]}"/>')
        cursor += w
    out.append("</g>")
    return out


def sans_width(text: str, size: float) -> float:
    """Rough advance width of Space Grotesk text, good enough for layout."""
    narrow, wide = set("iljtfrI.,:;'!|() "), set("mwMWOQGCD%")
    units = sum(0.32 if ch in narrow else 0.82 if ch in wide else 0.68 if ch.isupper() else 0.56 for ch in text)
    return units * size


def lang_legend(shares, x, y, width, size) -> list[str]:
    out = []
    cursor = x
    for i, (name, share) in enumerate(shares):
        pct = f"{share:.0f}%"
        item_w = size * 0.95 + sans_width(name, size) + 8 + len(pct) * size * 0.6
        if cursor + item_w > x + width + 1:
            break
        out.append(f'<rect x="{cursor:.1f}" y="{y - size * 0.68:.1f}" width="{size * 0.6:.1f}" height="{size * 0.6:.1f}" rx="1.5" fill="{GRAYS[min(i, 4)]}"/>')
        out.append(t(cursor + size * 0.95, y, name, size, C["muted"]))
        out.append(t(cursor + size * 0.95 + sans_width(name, size) + 8, y, pct, size * 0.92, C["dim"], mono=True))
        cursor += item_w + size * 1.5
    return out


def metric_row(entry: dict, x: float, y: float, size: float) -> list[str]:
    def unit(n, word):
        return word if n == 1 else word + "s"

    stars, forks = entry.get("stars", 0), entry.get("forks", 0)
    items = [("star", fmt(stars), unit(stars, "star")), ("fork", fmt(forks), unit(forks, "fork"))]
    if entry.get("installs"):
        items.append(("download", fmt(entry["installs"]), unit(entry["installs"], "install")))
    out = []
    cursor = x
    for kind, value, label in items:
        out.append(icon(kind, cursor, y - size * 0.92, size, C["text"]))
        cursor += size * 1.45
        out.append(t(cursor, y, value, size, weight=600))
        cursor += sans_width(value, size) * 1.05 + 5
        out.append(t(cursor, y, label, size, C["dim"]))
        cursor += sans_width(label, size) + size * 1.6
    return out


def chart_span_label() -> str:
    start = date.today() - timedelta(weeks=52)
    return start.strftime("%b %Y").upper()


def repo_desc(item: dict, entry: dict) -> str:
    total = sum(entry.get("commits") or [])
    parts = [
        f"{item['title']}: {item['description']}",
        f"{entry.get('stars', 0)} stars, {entry.get('forks', 0)} forks",
    ]
    if entry.get("installs"):
        parts.append(f"{entry['installs']:,} installs")
    parts.append(f"{total} commits in the last 52 weeks")
    shares = lang_share(entry)
    if shares:
        parts.append("languages: " + ", ".join(f"{n} {p:.0f}%" for n, p in shares))
    return "; ".join(parts) + "."


def repo_desktop(index: int, item: dict, entry: dict) -> str:
    W, H = 880, 236
    commits = entry.get("commits") or []
    shares = lang_share(entry)
    rx, rw = 534, W - 40 - 534
    body = [
        t(40, 48, f"{index:02d}", 11.5, C["accent"], mono=True, weight=600, spacing=1),
        t(66, 48, item["category"], 11, C["dim"], mono=True, spacing=1.2),
        t(40, 92, item["title"], 30, weight=500, spacing=-0.6),
    ]
    for i, line in enumerate(wrap(item["description"], 54)[:2]):
        body.append(t(40, 124 + i * 22, line, 15, C["muted"]))
    body.append(t(40, 182, fit_tags(item["tags"], 52), 11.5, C["dim"], mono=True, spacing=0.2))
    body.extend(metric_row(entry, 40, 210, 14))
    body.append(vline(504, 34, 202))
    body.append(t(rx, 48, "COMMITS · 52 WEEKS", 10.5, C["dim"], mono=True, spacing=1.2))
    body.append(t(W - 40, 48, fmt(sum(commits)), 13, anchor="end", weight=600))
    body.extend(commit_chart(commits, rx, 124, rw, 58))
    body.append(t(rx, 142, chart_span_label(), 9.5, C["dim"], mono=True, spacing=0.8))
    body.append(t(W - 40, 142, "NOW", 9.5, C["dim"], mono=True, anchor="end", spacing=0.8))
    body.append(t(rx, 172, "LANGUAGES", 10.5, C["dim"], mono=True, spacing=1.2))
    body.extend(lang_bar(shares, rx, 182, rw))
    body.extend(lang_legend(shares, rx, 212, rw, 12))
    return svg(W, H, item["title"], repo_desc(item, entry), body)


def repo_mobile(index: int, item: dict, entry: dict) -> str:
    W = 480
    commits = entry.get("commits") or []
    shares = lang_share(entry)
    lines = wrap(item["description"], 38)[:3]
    y = 128 + len(lines) * 27
    body = [
        t(28, 46, f"{index:02d}", 13, C["accent"], mono=True, weight=600),
        t(58, 46, item["category"], 12, C["dim"], mono=True, spacing=0.6),
        t(28, 94, item["title"], 32, weight=500, spacing=-0.6),
    ]
    for i, line in enumerate(lines):
        body.append(t(28, 132 + i * 27, line, 18.5, C["muted"]))
    body.append(t(28, y + 12, fit_tags(item["tags"], 46), 13, C["dim"], mono=True))
    body.extend(metric_row(entry, 28, y + 48, 17))
    y += 76
    body.append(hline(28, W - 28, y))
    body.append(t(28, y + 34, "COMMITS · 52 WEEKS", 12, C["dim"], mono=True, spacing=1))
    body.append(t(W - 28, y + 34, fmt(sum(commits)), 15, anchor="end", weight=600))
    body.extend(commit_chart(commits, 28, y + 112, W - 56, 62))
    body.append(t(28, y + 132, chart_span_label(), 11, C["dim"], mono=True))
    body.append(t(W - 28, y + 132, "NOW", 11, C["dim"], mono=True, anchor="end"))
    body.append(t(28, y + 168, "LANGUAGES", 12, C["dim"], mono=True, spacing=1))
    body.extend(lang_bar(shares, 28, y + 180, W - 56, 7))
    body.extend(lang_legend(shares, 28, y + 212, W - 56, 14))
    H = int(y + 238)
    return svg(W, H, item["title"], repo_desc(item, entry), body)


def render(data: dict) -> None:
    CARD_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "header-desktop.svg": header_desktop(),
        "header-mobile.svg": header_mobile(),
        "impact-desktop.svg": impact_desktop(data),
        "impact-mobile.svg": impact_mobile(data),
    }
    for index, item in enumerate(FEATURED, start=1):
        entry = data.get("repos", {}).get(item["repo"], {})
        files[f"repo-{item['slug']}-desktop.svg"] = repo_desktop(index, item, entry)
        files[f"repo-{item['slug']}-mobile.svg"] = repo_mobile(index, item, entry)
    for name, content in files.items():
        (CARD_DIR / name).write_text(content, encoding="utf-8")
    print(f"Wrote {len(files)} cards to {CARD_DIR.relative_to(ROOT)}/")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--render-only", action="store_true", help="skip the network and render from the cache")
    args = parser.parse_args()

    data = load_cache()
    if not args.render_only:
        data = fetch(data)
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        DATA_FILE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(
            f"Fetched: {fmt(data.get('installs'))} installs, {fmt(data.get('stars'))} stars, "
            f"{fmt(data.get('views'))} profile views."
        )
    render(data)


if __name__ == "__main__":
    main()
