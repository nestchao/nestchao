#!/usr/bin/env python3
"""Generate the white, minimalist cards used in the profile README.

Two steps, both standard-library only:

1. fetch   - pulls live numbers from the GitHub REST API (stars, release
             downloads, languages) and the profile view
             counter, then caches them in assets/data/profile.json. Anything
             that fails to load keeps its last known value.
   The contribution calendar (commits, streaks) comes from the GraphQL API.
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

# Each featured project gets a card. "flow" is the "How it works" diagram:
# up to five (title, detail) steps, left to right; the last one is the result.
FEATURED = [
    {
        "repo": "Hotspot-Bypass-VPN-Unlimited-Hotspot",
        "slug": "hotspot",
        "title": "Hotspot Bypass VPN",
        "category": "ANDROID · WINDOWS · NETWORKING",
        "description": "Share your phone's mobile data with Windows and Android over Wi-Fi Direct. No root, low latency.",
        "tags": ["Kotlin", "Python", "SOCKS5", "tun2socks", "Wintun"],
        "flow": [
            ("Host phone", "mobile data"),
            ("Wi-Fi Direct", "2.4 / 5 GHz group"),
            ("SOCKS5 proxy", "runs on the phone"),
            ("tun2socks", "Wintun VPN tunnel"),
            ("Laptops, phones", "all traffic shared"),
        ],
        "note": "No root · many clients at once · Windows client with a one-click GUI",
    },
    {
        "repo": "SonicBrief",
        "slug": "sonicbrief",
        "title": "SonicBrief",
        "category": "AI · ANDROID · WINDOWS · MCP",
        "description": "Video and audio to timestamped transcripts and clean summaries. Local Whisper, no accounts, no uploads.",
        "tags": ["Kotlin", "Tauri", "faster-whisper", "MCP", "Chrome"],
        "flow": [
            ("Link or file", "YouTube · Bilibili · MP4"),
            ("yt-dlp + FFmpeg", "fetch, extract audio"),
            ("faster-whisper", "on device · CUDA/CPU"),
            ("Transcript", "timestamped · SRT"),
            ("Summary", "Gemini, optional"),
        ],
        "note": "One engine, four ways in: Windows app · Android app · Chrome extension · MCP server",
    },
    {
        "repo": "Synapse-Flow",
        "slug": "synapse-flow",
        "title": "Synapse Flow",
        "category": "AI · AGENTS · RAG",
        "description": "An AI study hub and code workspace: notes from PDFs, a paper solver, and an agent that syncs your repos.",
        "tags": ["C++20", "Python", "Flutter", "FAISS", "Tree-sitter"],
        "flow": [
            ("PDFs and repos", "notes · papers · code"),
            ("Parse", "OCR · Tree-sitter AST"),
            ("Index", "FAISS · code graph"),
            ("C++ agent", "Gemini · tools · gRPC"),
            ("Answers, edits", "Flutter · VS Code"),
        ],
        "note": "Flask backend · C++20 agent engine over gRPC · Flutter app · VS Code extension",
    },
    {
        "repo": "Code-Context-Aggregator",
        "slug": "code-context",
        "title": "Code Context Aggregator",
        "category": "DEVELOPER TOOLS · LLM",
        "description": "Pick files from a visual tree and pack the right code context for LLMs, split by token budget.",
        "tags": ["JavaScript", "Node.js", "tiktoken", "Windows"],
        "flow": [
            ("Project folder", "any codebase"),
            ("File tree", "pick · auto-detect"),
            ("tiktoken", "count tokens"),
            ("Split", "by token budget"),
            ("LLM context", "+ structure.txt"),
        ],
        "note": "Node.js + Express · saved project profiles · ships as a single Windows .exe",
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
.fx {{ animation: fx 2.4s ease-in-out infinite; opacity: 0; }}
.fy {{ animation: fy 2.4s ease-in-out infinite; opacity: 0; }}
@keyframes fx {{ 0% {{ transform: translateX(0); opacity: 0; }} 20%, 80% {{ opacity: 1; }} 100% {{ transform: translateX(var(--d)); opacity: 0; }} }}
@keyframes fy {{ 0% {{ transform: translateY(0); opacity: 0; }} 20%, 80% {{ opacity: 1; }} 100% {{ transform: translateY(var(--d)); opacity: 0; }} }}
@media (prefers-reduced-motion: reduce) {{ .fx, .fy {{ animation: none; opacity: 0; }} }}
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
        "commit": '<circle cx="8" cy="8" r="2.6"/><path d="M1.5 8h3.9M10.6 8h3.9" stroke-linecap="round"/>',
        "flame": '<path d="M8 14.4c2.7 0 4.6-1.9 4.6-4.5 0-2.4-1.5-3.7-2.4-5.6-.4 1.5-1.2 2.3-2 2.6.2-2.2-.6-4.2-2.4-5.3.3 2.6-2.4 4.2-2.4 7.5 0 2.9 2 5.3 4.6 5.3z" stroke-linejoin="round"/>',
        "grid": '<rect x="2" y="2" width="5" height="5" rx="1"/><rect x="9" y="2" width="5" height="5" rx="1"/><rect x="2" y="9" width="5" height="5" rx="1"/><rect x="9" y="9" width="5" height="5" rx="1"/>',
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


CONTRIB_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""


def graphql(query: str, variables: dict) -> dict | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        request = urllib.request.Request(
            "https://api.github.com/graphql",
            data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "profile-readme-cards",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return None
    elif shutil.which("gh"):
        args = ["gh", "api", "graphql", "-f", f"query={query}"]
        for key, value in variables.items():
            args += ["-F", f"{key}={value}"]
        result = subprocess.run(args, capture_output=True, text=True, timeout=60)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            return None
    else:
        return None
    if not isinstance(payload, dict) or payload.get("errors") or not payload.get("data"):
        return None
    return payload["data"]


def level(count: int) -> int:
    """Bucket a day's contributions into 0 (none) to 5 (busiest)."""
    for lvl, ceiling in enumerate((0, 2, 5, 10, 20)):
        if count <= ceiling:
            return lvl
    return 5


def streaks(counts: list[int]) -> tuple[int, int]:
    longest = run = 0
    for count in counts:
        run = run + 1 if count > 0 else 0
        longest = max(longest, run)
    # Today does not break the streak until the day is over.
    index = len(counts) - 1
    if index >= 0 and counts[index] == 0:
        index -= 1
    current = 0
    while index >= 0 and counts[index] > 0:
        current += 1
        index -= 1
    return current, longest


def contribution_activity() -> dict | None:
    data = graphql(CONTRIB_QUERY, {"login": LOGIN})
    if not data or not data.get("user"):
        return None
    collection = data["user"]["contributionsCollection"]
    calendar = collection["contributionCalendar"]
    days = sorted(
        (d["date"], int(d["contributionCount"])) for week in calendar["weeks"] for d in week["contributionDays"]
    )
    counts = [count for _, count in days]
    current, longest = streaks(counts)
    return {
        "as_of": days[-1][0] if days else None,
        "commits": int(collection["totalCommitContributions"]),
        "contributions": int(calendar["totalContributions"]),
        "current_streak": current,
        "longest_streak": longest,
        "best_day": max(counts, default=0),
        "active_days": sum(1 for c in counts if c > 0),
        "days": [[day, level(count)] for day, count in days],
    }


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
        entry.pop("commits", None)
        langs = languages(name)
        if langs is not None:
            entry["languages"] = langs
        data["repos"][name] = entry

    activity = contribution_activity()
    if activity is not None:
        data["activity"] = activity
    else:
        print("  ! contribution calendar unavailable, keeping cached activity", file=sys.stderr)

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


def install_rows(data: dict) -> list[tuple[str, int]]:
    """Installs per featured project, with everything else grouped together."""
    downloads = data.get("downloads", {})
    rows = [(f["title"], downloads.get(f["repo"], 0)) for f in FEATURED]
    rows = sorted((row for row in rows if row[1] > 0), key=lambda row: -row[1])
    featured = {f["repo"] for f in FEATURED}
    rest = sum(v for n, v in downloads.items() if n not in featured)
    if rest:
        rows.append(("Other projects", rest))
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


HEAT = ["#F1F2F4", "#DADCE0", "#B4B8BE", "#868A92", "#4D5057", "#111113"]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def activity_metrics(act: dict) -> list[tuple[str, str, str, str, str]]:
    def days(n):
        return "day" if n == 1 else "days"

    cur, best = act.get("current_streak"), act.get("longest_streak")
    return [
        ("commit", "COMMITS", fmt(act.get("commits")), "", "in the last 12 months"),
        ("grid", "CONTRIBUTIONS", fmt(act.get("contributions")), "", "commits, PRs, issues, reviews"),
        ("flame", "CURRENT STREAK", fmt(cur), days(cur or 0), "days in a row, up to today"),
        ("flame", "LONGEST STREAK", fmt(best), days(best or 0), "best run this year"),
    ]


def heatmap(act: dict, x: float, y: float, width: float, weeks: int, label_size: float) -> tuple[list[str], float]:
    days = act.get("days") or []
    columns = min(weeks, (len(days) + 6) // 7)
    start = max(0, ((len(days) + 6) // 7 - columns) * 7)
    visible = days[start:]
    step = width / columns
    cell = step * 0.8
    streak_from = len(days) - (act.get("current_streak") or 0)
    # A zero today does not end the streak, so shift the highlight back a day.
    if days and days[-1][1] == 0 and act.get("current_streak"):
        streak_from -= 1
    out = []
    last_label = -10
    prev_month = None
    for col in range(columns):
        week = visible[col * 7 : col * 7 + 7]
        if not week:
            break
        month = int(week[0][0][5:7])
        if month != prev_month and col - last_label >= 3 and (col > 0 or int(week[0][0][8:10]) <= 7):
            out.append(t(x + col * step, y - 9, MONTHS[month - 1], label_size, C["dim"], mono=True, spacing=0.6))
            last_label = col
        prev_month = month
    for i, (_, lvl) in enumerate(visible):
        col, row = divmod(i, 7)
        absolute = start + i
        in_streak = absolute >= streak_from and lvl > 0
        fill = C["accent"] if in_streak else HEAT[lvl]
        opacity = f' fill-opacity="{0.45 + 0.11 * lvl:.2f}"' if in_streak else ""
        out.append(
            f'<rect x="{x + col * step:.1f}" y="{y + row * step:.1f}" width="{cell:.1f}" height="{cell:.1f}" rx="{cell * 0.22:.1f}" fill="{fill}"{opacity}/>'
        )
    return out, 7 * step - (step - cell)


def heat_legend(x_right: float, y: float, size: float, cell: float) -> list[str]:
    out = []
    cursor = x_right
    label = "current streak"
    cursor -= sans_width(label, size)
    out.append(t(cursor, y, label, size, C["dim"]))
    cursor -= cell + 6
    out.append(f'<rect x="{cursor:.1f}" y="{y - cell + 1:.1f}" width="{cell}" height="{cell}" rx="{cell * 0.22:.1f}" fill="{C["accent"]}"/>')
    cursor -= 22
    out.append(t(cursor, y, "More", size, C["dim"], anchor="end"))
    cursor -= sans_width("More", size) + 6 + len(HEAT) * (cell + 3)
    for i, color in enumerate(HEAT):
        out.append(f'<rect x="{cursor + i * (cell + 3):.1f}" y="{y - cell + 1:.1f}" width="{cell}" height="{cell}" rx="{cell * 0.22:.1f}" fill="{color}"/>')
    out.append(t(cursor - 6, y, "Less", size, C["dim"], anchor="end"))
    return out


def activity_desc(act: dict) -> str:
    return (
        f"Activity over the last 12 months: {fmt(act.get('commits'))} commits, "
        f"{fmt(act.get('contributions'))} contributions, current streak {fmt(act.get('current_streak'))} days, "
        f"longest streak {fmt(act.get('longest_streak'))} days, best day {fmt(act.get('best_day'))} contributions, "
        f"{fmt(act.get('active_days'))} active days. Includes a contribution heatmap."
    )


def activity_desktop(data: dict) -> str:
    W, H = 880, 396
    act = data.get("activity") or {}
    col = (W - 80) / 4
    body = [
        t(40, 46, "ACTIVITY", 11, C["muted"], mono=True, spacing=1.6),
        t(W - 40, 46, "LAST 12 MONTHS", 10.5, C["dim"], mono=True, anchor="end", spacing=1.0),
        hline(40, W - 40, 64),
    ]
    for i, (kind, label, value, unit, caption) in enumerate(activity_metrics(act)):
        x = 40 + i * col + (22 if i else 0)
        body.append(icon(kind, x, 88, 14, C["accent"] if kind == "flame" and i == 2 else C["text"]))
        body.append(t(x + 21, 100, label, 10.5, C["muted"], mono=True, spacing=1.2))
        body.append(t(x - 2, 152, value, 46, weight=300, spacing=-1.2))
        if unit:
            body.append(t(x + sans_width(value, 46) * 0.95 + 4, 152, unit, 15, C["dim"]))
        body.append(t(x, 178, caption, 12, C["dim"]))
        if i:
            body.append(vline(40 + i * col, 84, 182))
    body.append(hline(40, W - 40, 204))
    cells, grid_h = heatmap(act, 40, 240, W - 80 + 3, 53, 9.5)
    body.extend(cells)
    fy = 240 + grid_h + 34
    body.append(
        t(40, fy, f"Best day {fmt(act.get('best_day'))} contributions  ·  {fmt(act.get('active_days'))} active days", 12, C["dim"])
    )
    body.extend(heat_legend(W - 40, fy, 12, 10))
    H = int(fy + 26)
    return svg(W, H, "Activity", activity_desc(act), body)


def activity_mobile(data: dict) -> str:
    W = 480
    act = data.get("activity") or {}
    body = [
        t(28, 46, "ACTIVITY", 13, C["muted"], mono=True, spacing=1.6),
        t(W - 28, 46, "LAST 12 MONTHS", 12, C["dim"], mono=True, anchor="end", spacing=0.8),
        hline(28, W - 28, 66),
    ]
    for i, (kind, label, value, unit, caption) in enumerate(activity_metrics(act)):
        cx = 28 + (i % 2) * 222
        cy = 104 + (i // 2) * 112
        label = label.replace("CONTRIBUTIONS", "CONTRIB.")
        body.append(icon(kind, cx, cy - 13, 15, C["accent"] if i == 2 else C["text"]))
        body.append(t(cx + 23, cy, label, 12.5, C["muted"], mono=True, spacing=1.0))
        body.append(t(cx - 2, cy + 50, value, 44, weight=300, spacing=-1.2))
        if unit:
            body.append(t(cx + sans_width(value, 44) * 0.95 + 4, cy + 50, unit, 16, C["dim"]))
        body.append(t(cx, cy + 74, caption.replace("commits, PRs, issues, reviews", "commits, PRs, issues"), 13.5, C["dim"]))
    body.append(vline(240, 84, 300))
    body.append(hline(28, W - 28, 196))
    body.append(hline(28, W - 28, 318))
    body.append(t(28, 350, "LAST 26 WEEKS", 12, C["dim"], mono=True, spacing=1.0))
    cells, grid_h = heatmap(act, 28, 384, W - 56 + 3, 26, 11)
    body.extend(cells)
    fy = 384 + grid_h + 36
    body.append(t(28, fy, f"Best day {fmt(act.get('best_day'))}  ·  {fmt(act.get('active_days'))} active days", 14, C["dim"]))
    body.extend(heat_legend(W - 28, fy + 30, 13, 11))
    H = int(fy + 56)
    return svg(W, H, "Activity", activity_desc(act), body)


def lang_share(entry: dict, top: int = 3) -> list[tuple[str, float]]:
    langs = entry.get("languages") or []
    total = sum(size for _, size in langs) or 1
    shares = [(name, size / total * 100) for name, size in langs]
    head = [item for item in shares[:top] if item[1] >= 1]
    rest = 100 - sum(p for _, p in head)
    if rest >= 1:
        head.append(("Other", rest))
    return head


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
    units = sum(
        0.32 if ch in narrow else 0.4 if ch == "1" else 0.82 if ch in wide else 0.68 if ch.isupper() else 0.56
        for ch in text
    )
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


def fit_size(text: str, size: float, width: float, mono: bool = False, floor: float = 8.5) -> float:
    while size > floor:
        w = len(text) * size * 0.6 if mono else sans_width(text, size)
        if w <= width:
            break
        size -= 0.5
    return size


def flow_row(steps, x: float, y: float, width: float, height: float = 64, gap: float = 30) -> list[str]:
    """Horizontal pipeline: boxes joined by arrows, with a dot travelling along each arrow."""
    n = len(steps)
    w = (width - gap * (n - 1)) / n
    out = []
    for i, (title, detail) in enumerate(steps):
        bx = x + i * (w + gap)
        last = i == n - 1
        fill, stroke = (C["text"], C["text"]) if last else ("#FAFAFB", C["tick"])
        out.append(f'<rect x="{bx:.1f}" y="{y}" width="{w:.1f}" height="{height}" rx="10" fill="{fill}" stroke="{stroke}"/>')
        cx = bx + w / 2
        ts = fit_size(title, 14, w - 18)
        ds = fit_size(detail, 10, w - 14, mono=True)
        out.append(t(cx, y + height / 2 - 2, title, ts, "#FFFFFF" if last else C["text"], weight=500, anchor="middle"))
        out.append(t(cx, y + height / 2 + 16, detail, ds, GRAYS[2], mono=True, anchor="middle"))
        if not last:
            ax1, ax2, ay = bx + w + 5, bx + w + gap - 5, y + height / 2
            out.append(f'<line x1="{ax1:.1f}" y1="{ay}" x2="{ax2 - 1:.1f}" y2="{ay}" stroke="{GRAYS[3]}" stroke-width="1.2"/>')
            out.append(f'<path d="M{ax2 - 4:.1f} {ay - 3.5}L{ax2:.1f} {ay}L{ax2 - 4:.1f} {ay + 3.5}" stroke="{GRAYS[3]}" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')
            out.append(
                f'<circle class="fx" style="--d:{ax2 - ax1 - 6:.0f}px;animation-delay:{i * 0.6:.1f}s" cx="{ax1 + 1:.1f}" cy="{ay}" r="2.6" fill="{C["accent"]}"/>'
            )
    return out


def flow_column(steps, x: float, y: float, width: float, height: float = 52, gap: float = 22) -> list[str]:
    """Vertical pipeline for the mobile cards."""
    out = []
    n = len(steps)
    for i, (title, detail) in enumerate(steps):
        by = y + i * (height + gap)
        last = i == n - 1
        fill, stroke = (C["text"], C["text"]) if last else ("#FAFAFB", C["tick"])
        out.append(f'<rect x="{x}" y="{by:.1f}" width="{width}" height="{height}" rx="10" fill="{fill}" stroke="{stroke}"/>')
        out.append(t(x + 18, by + height / 2 + 6, f"{i + 1}", 13, C["accent"] if not last else "#FFFFFF", mono=True, weight=600))
        out.append(t(x + 44, by + height / 2 + 6.5, title, 18, "#FFFFFF" if last else C["text"], weight=500))
        ds = fit_size(detail, 13, width - 64 - sans_width(title, 18) - 16, mono=True)
        out.append(t(x + width - 18, by + height / 2 + 5, detail, ds, GRAYS[2], mono=True, anchor="end"))
        if not last:
            cx, ay1, ay2 = x + 26, by + height + 4, by + height + gap - 4
            out.append(f'<line x1="{cx}" y1="{ay1:.1f}" x2="{cx}" y2="{ay2 - 1:.1f}" stroke="{GRAYS[3]}" stroke-width="1.2"/>')
            out.append(f'<path d="M{cx - 3.5} {ay2 - 4:.1f}L{cx} {ay2:.1f}L{cx + 3.5} {ay2 - 4:.1f}" stroke="{GRAYS[3]}" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')
            out.append(
                f'<circle class="fy" style="--d:{ay2 - ay1 - 4:.0f}px;animation-delay:{i * 0.6:.1f}s" cx="{cx}" cy="{ay1 + 1:.1f}" r="2.6" fill="{C["accent"]}"/>'
            )
    return out


def lang_rows(shares, x: float, y: float, width: float, size: float, step: float) -> list[str]:
    out = []
    for i, (name, share) in enumerate(shares[:4]):
        ry = y + i * step
        out.append(t(x, ry, name, size, C["text"] if i == 0 else C["muted"]))
        out.append(t(x + width, ry, f"{share:.0f}%", size * 0.88, C["dim"], mono=True, anchor="end"))
        out.append(f'<rect x="{x}" y="{ry + 7}" width="{width}" height="3" rx="1.5" fill="{C["faint"]}"/>')
        out.append(f'<rect x="{x}" y="{ry + 7}" width="{max(3, width * share / 100):.1f}" height="3" rx="1.5" fill="{GRAYS[min(i, 3)]}"/>')
    return out


def repo_desc(item: dict, entry: dict) -> str:
    parts = [
        f"{item['title']}: {item['description']}",
        f"{entry.get('stars', 0)} stars, {entry.get('forks', 0)} forks",
    ]
    if entry.get("installs"):
        parts.append(f"{entry['installs']:,} installs")
    parts.append("How it works: " + " → ".join(f"{a} ({b})" for a, b in item["flow"]))
    shares = lang_share(entry)
    if shares:
        parts.append("languages: " + ", ".join(f"{n} {p:.0f}%" for n, p in shares))
    return "; ".join(parts) + "."


def repo_desktop(index: int, item: dict, entry: dict) -> str:
    W, H = 880, 404
    shares = lang_share(entry)
    rx, rw = 572, W - 40 - 572
    body = [
        t(40, 48, f"{index:02d}", 11.5, C["accent"], mono=True, weight=600, spacing=1),
        t(66, 48, item["category"], 11, C["dim"], mono=True, spacing=1.2),
        t(40, 92, item["title"], 30, weight=500, spacing=-0.6),
    ]
    for i, line in enumerate(wrap(item["description"], 60)[:2]):
        body.append(t(40, 124 + i * 22, line, 15, C["muted"]))
    body.append(t(40, 182, fit_tags(item["tags"], 60), 11.5, C["dim"], mono=True, spacing=0.2))
    body.extend(metric_row(entry, 40, 210, 14))
    body.append(vline(540, 34, 214))
    body.append(t(rx, 48, "LANGUAGES", 10.5, C["dim"], mono=True, spacing=1.2))
    body.extend(lang_rows(shares, rx, 80, rw, 13, 36))
    body.append(hline(40, W - 40, 238))
    body.append(t(40, 270, "HOW IT WORKS", 10.5, C["dim"], mono=True, spacing=1.3))
    body.extend(flow_row(item["flow"], 40, 290, W - 80))
    body.append(t(40, 384, item["note"], 12, C["dim"]))
    return svg(W, H, item["title"], repo_desc(item, entry), body)


def repo_mobile(index: int, item: dict, entry: dict) -> str:
    W = 480
    shares = lang_share(entry)
    lines = wrap(item["description"], 38)[:4]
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
    body.append(t(28, y + 34, "HOW IT WORKS", 12, C["dim"], mono=True, spacing=1))
    steps = item["flow"]
    body.extend(flow_column(steps, 28, y + 52, W - 56))
    y += 52 + len(steps) * 74 - 22
    note_lines = wrap(item["note"], 44)[:3]
    for i, line in enumerate(note_lines):
        body.append(t(28, y + 30 + i * 22, line, 14.5, C["dim"]))
    y += 30 + len(note_lines) * 22
    body.append(hline(28, W - 28, y))
    body.append(t(28, y + 34, "LANGUAGES", 12, C["dim"], mono=True, spacing=1))
    body.extend(lang_bar(shares, 28, y + 46, W - 56, 7))
    body.extend(lang_legend(shares, 28, y + 78, W - 56, 14))
    H = int(y + 104)
    return svg(W, H, item["title"], repo_desc(item, entry), body)


def render(data: dict) -> None:
    CARD_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "header-desktop.svg": header_desktop(),
        "header-mobile.svg": header_mobile(),
        "impact-desktop.svg": impact_desktop(data),
        "impact-mobile.svg": impact_mobile(data),
        "activity-desktop.svg": activity_desktop(data),
        "activity-mobile.svg": activity_mobile(data),
    }
    for index, item in enumerate(FEATURED, start=1):
        entry = data.get("repos", {}).get(item["repo"], {})
        files[f"repo-{item['slug']}-desktop.svg"] = repo_desktop(index, item, entry)
        files[f"repo-{item['slug']}-mobile.svg"] = repo_mobile(index, item, entry)
    for name, content in files.items():
        (CARD_DIR / name).write_text(content, encoding="utf-8")
    for stale in CARD_DIR.glob("repo-*.svg"):
        if stale.name not in files:
            stale.unlink()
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
