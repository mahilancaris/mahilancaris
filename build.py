#!/usr/bin/env python3
"""Build animated black and red dot-matrix GitHub Profile README for APWebX (mahilancaris).

One command (`python3 build.py` or `.\\.venv\\Scripts\\python.exe build.py`) regenerates:
  - assets/portrait.webp, assets/face.webp, assets/intro_dots.json
  - assets/hero.svg, header-about.svg, about.svg, divider.svg, header-stats.svg, stats.svg, footer.svg
  - README.md
  - .github/workflows/update-readme.yml
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import math
import os
import random
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from portrait import build_portrait_assets

# ---------------------------------------------------------------------------
# Profile configuration (factual values from user + GitHub API; clearly noted)
# ---------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "username": "mahilancaris",
    "name": "Mahilan Christy",
    "role": "Web & Infrastructure Builder",
    "extra": "Founder, APWebX · Jaffna, Sri Lanka",
    "tagline": "Building reliable web apps and server tools.",
    "phrases": [
        "apwebx.lk",
        "TypeScript & Python",
        "vps-monitor",
    ],
    "theme_name": "crimson",
    "cache_ver": "crimson2",
    "theme_rgb": (229, 9, 20),  # Primary Red #E50914
    "links": [
        ("Website", "https://apwebx.lk", "E50914"),
        ("GitHub", "https://github.com/mahilancaris", "8B0000"),
    ],
    # One-line descriptions written ONLY after reading repos that lack a GitHub description
    "repo_descriptions_override": {
        "vps-monitor": "Mobile-first multi-server infrastructure monitoring PWA for Ubuntu VPS fleets.",
    },
}

# Theme palette: Deep Black #080808, Rich Black #101010, Charcoal #191919,
# Primary Red #E50914, Neon Red #FF2020, Dark Red #8B0000, White #FFFFFF, Light Gray #BDBDBD
CHART_COLORS = ("#E50914", "#FFFFFF", "#BDBDBD")  # high-contrast, colour-blind-safe luminance trio

FONT_STACK = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
MONO_STACK = "'Cascadia Code', 'SFMono-Regular', Consolas, 'Liberation Mono', monospace"

ROOT = Path(__file__).parent


def esc(text: str) -> str:
    """XML/SVG-safe escaping (always escapes &, <, >, quotes)."""
    return html.escape(str(text), quote=True)


def b64_webp(path: Path) -> str:
    raw = path.read_bytes()
    return "data:image/webp;base64," + base64.b64encode(raw).decode("ascii")


def fit_font_size(text: str, max_width: float, max_size: float, min_size: float, avg_char_ratio: float = 0.56) -> float:
    """Estimate a safe font size so text never exceeds max_width."""
    if not text:
        return max_size
    # Account for wide uppercase glyphs slightly
    est_units = sum(0.68 if c.isupper() else (0.34 if c in " iIl.,':;|!" else avg_char_ratio) for c in text)
    if est_units <= 0:
        return max_size
    size = max_width / est_units
    return round(max(min_size, min(max_size, size)), 1)


def wrap_lines(text: str, max_chars: int, max_lines: int = 2) -> list[str]:
    """Simple word wrapper with clean ellipsis if truncated."""
    words = text.strip().split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                cur = w
            else:
                lines.append(w[: max_chars - 1] + "…")
                cur = ""
            if len(lines) == max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    elif cur and len(lines) == max_lines:
        last = lines[-1]
        if len(last) > max_chars - 1:
            last = last[: max_chars - 1]
        lines[-1] = last.rstrip(".,;:") + "…"
    return lines


def format_date(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        d = dt.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return d.strftime("%b %d, %Y")
    except Exception:
        return iso_str[:10]


def format_bytes(b: int) -> str:
    if b >= 1_000_000:
        return f"{b / 1_000_000:.1f} MB"
    if b >= 1_000:
        return f"{b / 1_000:.1f} KB"
    return f"{b} B"


# ---------------------------------------------------------------------------
# GitHub API Data Fetching (GraphQL with token, else public REST + calendar)
# ---------------------------------------------------------------------------
def get_github_token() -> str | None:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok.strip()
    try:
        out = subprocess.check_output(["gh", "auth", "token"], stderr=subprocess.DEVNULL, text=True, timeout=5)
        tok = out.strip()
        return tok if tok else None
    except Exception:
        return None


def http_get_json(url: str, token: str | None = None) -> dict | list:
    headers = {
        "User-Agent": "APWebX-Profile-README-Builder",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "APWebX-Profile-README-Builder"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_contributions_graphql(username: str, token: str) -> tuple[int, list[dict]]:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "APWebX-Profile-README-Builder",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    cal = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    return int(cal["totalContributions"]), [{"date": d["date"], "count": int(d["contributionCount"])} for d in days]


def fetch_contributions_public_html(username: str) -> tuple[int, list[dict]]:
    """Parse GitHub's public contributions calendar HTML (no token required)."""
    page = http_get_text(f"https://github.com/users/{username}/contributions")
    m_total = re.search(r"(\d[\d,]*)\s+contribution", page)
    total = int(m_total.group(1).replace(",", "")) if m_total else 0

    # Map element id -> date
    id_to_date: dict[str, str] = {}
    for m in re.finditer(r'id="(contribution-day-component-[^"]+)"[^>]*data-date="([^"]+)"', page):
        id_to_date[m.group(1)] = m.group(2)
    # Also handle reversed attribute order
    for m in re.finditer(r'data-date="([^"]+)"[^>]*id="(contribution-day-component-[^"]+)"', page):
        id_to_date[m.group(2)] = m.group(1)

    date_counts: dict[str, int] = {d: 0 for d in id_to_date.values()}
    for m in re.finditer(r'for="(contribution-day-component-[^"]+)"[^>]*>\s*([^<]+)</tool-tip>', page):
        comp_id, tip = m.group(1), m.group(2).strip()
        d = id_to_date.get(comp_id)
        if not d:
            continue
        mc = re.match(r"(\d+)\s+contribution", tip)
        if mc:
            date_counts[d] = int(mc.group(1))

    # Fallback if attribute names differ
    if not date_counts:
        for m in re.finditer(r'data-date="(\d{4}-\d{2}-\d{2})"', page):
            date_counts[m.group(1)] = 0

    days = [{"date": d, "count": date_counts[d]} for d in sorted(date_counts.keys())]
    return total, days


def fetch_github_data(username: str, cache_path: Path, offline: bool = False) -> dict:
    if offline and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    token = get_github_token()
    source = "graphql" if token else "rest"

    user = http_get_json(f"https://api.github.com/users/{username}", token)
    raw_repos = http_get_json(f"https://api.github.com/users/{username}/repos?per_page=100&type=owner", token)
    own_repos = [r for r in raw_repos if not r.get("fork")]

    repos_out = []
    lang_totals: dict[str, int] = {}
    for r in own_repos:
        langs = {}
        if r.get("languages_url"):
            try:
                langs = http_get_json(r["languages_url"], token)
            except Exception:
                langs = {}
        for k, v in langs.items():
            lang_totals[k] = lang_totals.get(k, 0) + int(v)
        repos_out.append({
            "name": r["name"],
            "description": (r.get("description") or "").strip(),
            "language": r.get("language") or "",
            "stars": int(r.get("stargazers_count") or 0),
            "forks": int(r.get("forks_count") or 0),
            "pushed_at": r.get("pushed_at"),
            "updated_at": r.get("updated_at"),
            "html_url": r.get("html_url"),
            "languages": langs,
        })

    # Sort most-starred first, then most recently pushed
    repos_out.sort(key=lambda x: (-x["stars"], x["pushed_at"] or ""), reverse=False)
    # Reverse pushed_at tie-breaker properly:
    repos_out.sort(key=lambda x: (x["stars"], x["pushed_at"] or ""), reverse=True)

    # Contributions (last year + daily)
    total_contribs = 0
    contrib_days: list[dict] = []
    try:
        if token:
            total_contribs, contrib_days = fetch_contributions_graphql(username, token)
        else:
            total_contribs, contrib_days = fetch_contributions_public_html(username)
    except Exception:
        total_contribs, contrib_days = 0, []

    # Build exact 30-day window ending today (or latest available calendar date)
    if contrib_days:
        last_date = dt.date.fromisoformat(contrib_days[-1]["date"])
    else:
        last_date = dt.date.today()
    day_map = {d["date"]: d["count"] for d in contrib_days}
    last_30_contribs = []
    for i in range(29, -1, -1):
        day = (last_date - dt.timedelta(days=i)).isoformat()
        last_30_contribs.append({"date": day, "count": int(day_map.get(day, 0))})

    # Cumulative forks series over last 30 days (honestly uses real total forks)
    total_forks = sum(r["forks"] for r in repos_out)
    total_stars = sum(r["stars"] for r in repos_out)
    last_30_forks = [{"date": d["date"], "count": total_forks} for d in last_30_contribs]

    data = {
        "fetched_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "user": {
            "login": user.get("login", username),
            "id": user.get("id", 0),
            "name": user.get("name") or username,
            "company": user.get("company") or "",
            "blog": user.get("blog") or "",
            "location": user.get("location") or "",
            "bio": user.get("bio") or "",
            "followers": int(user.get("followers") or 0),
            "following": int(user.get("following") or 0),
            "public_repos": int(user.get("public_repos") or len(repos_out)),
            "html_url": user.get("html_url") or f"https://github.com/{username}",
        },
        "stats": {
            "stars": total_stars,
            "forks": total_forks,
            "followers": int(user.get("followers") or 0),
            "contributions_year": total_contribs,
            "repos": int(user.get("public_repos") or len(repos_out)),
        },
        "repos": repos_out,
        "languages_bytes": dict(sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)),
        "last_30_contributions": last_30_contribs,
        "last_30_forks": last_30_forks,
    }

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


# ---------------------------------------------------------------------------
# Shared dreamy lavender ambient background (aurora blobs, dot grid, bokeh, stars)
# ---------------------------------------------------------------------------
def ambient_defs(prefix: str) -> str:
    return f"""
  <linearGradient id="{prefix}-bg" x1="0%" y1="0%" x2="100%" y2="100%">
    <stop offset="0%" stop-color="#080808"/>
    <stop offset="48%" stop-color="#101010"/>
    <stop offset="82%" stop-color="#191919"/>
    <stop offset="100%" stop-color="#080808"/>
  </linearGradient>
  <radialGradient id="{prefix}-aurora-a" cx="50%" cy="50%" r="50%">
    <stop offset="0%" stop-color="#E50914" stop-opacity="0.30"/>
    <stop offset="55%" stop-color="#8B0000" stop-opacity="0.14"/>
    <stop offset="100%" stop-color="#8B0000" stop-opacity="0"/>
  </radialGradient>
  <radialGradient id="{prefix}-aurora-b" cx="50%" cy="50%" r="50%">
    <stop offset="0%" stop-color="#FF2020" stop-opacity="0.22"/>
    <stop offset="60%" stop-color="#E50914" stop-opacity="0.09"/>
    <stop offset="100%" stop-color="#8B0000" stop-opacity="0"/>
  </radialGradient>
  <radialGradient id="{prefix}-aurora-c" cx="50%" cy="50%" r="50%">
    <stop offset="0%" stop-color="#8B0000" stop-opacity="0.28"/>
    <stop offset="65%" stop-color="#8B0000" stop-opacity="0.07"/>
    <stop offset="100%" stop-color="#080808" stop-opacity="0"/>
  </radialGradient>
  <pattern id="{prefix}-dotgrid" width="22" height="22" patternUnits="userSpaceOnUse">
    <circle cx="11" cy="11" r="0.9" fill="#E50914" fill-opacity="0.11"/>
  </pattern>
  <filter id="{prefix}-glow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="3.2" result="blur"/>
    <feMerge>
      <feMergeNode in="blur"/>
      <feMergeNode in="SourceGraphic"/>
    </feMerge>
  </filter>
  <filter id="{prefix}-softglow" x="-40%" y="-40%" width="180%" height="180%">
    <feGaussianBlur stdDeviation="5.5" result="blur"/>
    <feMerge>
      <feMergeNode in="blur"/>
      <feMergeNode in="SourceGraphic"/>
    </feMerge>
  </filter>
"""


def ambient_backdrop(width: int, height: int, prefix: str, seed: int = 7, radius: int = 20) -> str:
    rng = random.Random(seed)
    stars = []
    n_stars = max(14, int(width * height / 14000))
    for i in range(n_stars):
        cx = rng.uniform(18, width - 18)
        cy = rng.uniform(12, height - 12)
        r = rng.uniform(0.8, 2.0)
        delay = rng.uniform(0, 4.5)
        dur = rng.uniform(2.8, 5.2)
        stars.append(
            f'<circle class="twinkle" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
            f'fill="#FFFFFF" style="animation-delay:{delay:.2f}s;animation-duration:{dur:.2f}s"/>'
        )

    bokeh = []
    n_bokeh = max(5, int(width * height / 65000))
    for i in range(n_bokeh):
        cx = rng.uniform(40, width - 40)
        cy = rng.uniform(20, height - 20)
        r = rng.uniform(16, 46)
        delay = rng.uniform(0, 6.0)
        dur = rng.uniform(10.0, 16.0)
        bokeh.append(
            f'<circle class="bokeh" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
            f'fill="#BDBDBD" fill-opacity="0.045" style="animation-delay:-{delay:.2f}s;animation-duration:{dur:.2f}s"/>'
        )

    return f"""
  <rect x="0" y="0" width="{width}" height="{height}" rx="{radius}" fill="url(#{prefix}-bg)"/>
  <ellipse class="aurora-a" cx="{width*0.20:.0f}" cy="{height*0.25:.0f}" rx="{width*0.36:.0f}" ry="{height*0.58:.0f}" fill="url(#{prefix}-aurora-a)"/>
  <ellipse class="aurora-b" cx="{width*0.80:.0f}" cy="{height*0.32:.0f}" rx="{width*0.34:.0f}" ry="{height*0.55:.0f}" fill="url(#{prefix}-aurora-b)"/>
  <ellipse class="aurora-c" cx="{width*0.52:.0f}" cy="{height*0.92:.0f}" rx="{width*0.42:.0f}" ry="{height*0.45:.0f}" fill="url(#{prefix}-aurora-c)"/>
  <rect x="0" y="0" width="{width}" height="{height}" rx="{radius}" fill="url(#{prefix}-dotgrid)"/>
  <g>{''.join(bokeh)}</g>
  <g>{''.join(stars)}</g>
  <rect x="0.75" y="0.75" width="{width-1.5:.1f}" height="{height-1.5:.1f}" rx="{radius}" fill="none" stroke="#E50914" stroke-opacity="0.22" stroke-width="1.2"/>
"""


def ambient_css() -> str:
    return """
  .aurora-a { animation: driftA 18s ease-in-out infinite alternate; transform-origin: center; }
  .aurora-b { animation: driftB 22s ease-in-out infinite alternate; transform-origin: center; }
  .aurora-c { animation: driftC 16s ease-in-out infinite alternate; transform-origin: center; }
  .twinkle { animation: twinkle 3.6s ease-in-out infinite; }
  .bokeh { animation: floatBokeh 13s ease-in-out infinite alternate; }
  @keyframes driftA { from { transform: translate(-18px, -10px) scale(1); } to { transform: translate(26px, 16px) scale(1.08); } }
  @keyframes driftB { from { transform: translate(20px, -12px) scale(1.05); } to { transform: translate(-24px, 18px) scale(0.96); } }
  @keyframes driftC { from { transform: translate(-16px, 8px) scale(0.98); } to { transform: translate(18px, -12px) scale(1.06); } }
  @keyframes twinkle { 0%, 100% { opacity: 0.16; } 50% { opacity: 0.92; } }
  @keyframes floatBokeh { from { transform: translate(0px, 6px); opacity: 0.035; } to { transform: translate(10px, -12px); opacity: 0.085; } }
"""


def typed_tspans(text: str, start_delay: float, char_step: float, css_class: str = "ch") -> tuple[str, float]:
    """Return (<tspan>...</tspan> string, end_time)."""
    out = []
    t = start_delay
    for ch in text:
        safe = esc(ch)
        if ch == " ":
            out.append(f'<tspan class="{css_class}" style="animation-delay:{t:.2f}s"> </tspan>')
        else:
            out.append(f'<tspan class="{css_class}" style="animation-delay:{t:.2f}s">{safe}</tspan>')
        t += char_step
    return "".join(out), t


# ---------------------------------------------------------------------------
# Section 1: Hero (1000 x 480)
# ---------------------------------------------------------------------------
def build_hero_svg(cfg: dict, assets_dir: Path, out_path: Path) -> None:
    w, h = 1000, 480
    portrait_x, portrait_y, portrait_sz = 532, 16, 460
    left_max_w = 456.0  # x=56..512 (never touches portrait!)

    name = cfg["name"]
    role = cfg["role"]
    extra = cfg["extra"]
    tagline = cfg["tagline"]
    phrases = cfg["phrases"]

    # Dynamic font sizes so even very long names / roles stay neatly in left column
    name_size = fit_font_size(name, left_max_w, 56.0, 22.0, avg_char_ratio=0.58)
    role_size = fit_font_size(role, left_max_w, 22.0, 12.5, avg_char_ratio=0.53)
    extra_size = fit_font_size(extra, left_max_w, 15.5, 11.5, avg_char_ratio=0.52)
    tag_size = fit_font_size(tagline, left_max_w, 14.5, 11.0, avg_char_ratio=0.50)

    # Letter-by-letter typing sequence (finishes before ~7.5s)
    hi_tspans, t = typed_tspans("HI, I'M", 0.35, 0.065)
    name_tspans, t = typed_tspans(name, t + 0.12, min(0.085, 0.9 / max(len(name), 1)))
    role_tspans, t = typed_tspans(role, t + 0.18, min(0.042, 1.0 / max(len(role), 1)))
    extra_tspans, t = typed_tspans(extra, t + 0.15, min(0.030, 0.75 / max(len(extra), 1)))
    tag_tspans, t = typed_tspans(tagline, t + 0.15, min(0.025, 0.85 / max(len(tagline), 1)))
    loop_start = round(max(4.6, t + 0.25), 2)

    # Build 4,500+ intro dot circles with compact markup & CSS vars
    dots = json.loads((assets_dir / "intro_dots.json").read_text(encoding="utf-8"))
    rng = random.Random(42)
    dot_elems = []
    for (dx_p, dy_p, r, col) in dots:
        cx = round(portrait_x + dx_p, 1)
        cy = round(portrait_y + dy_p, 1)
        # Scatter from anywhere across the full 1000x480 hero card
        sx = int(round(rng.uniform(20, w - 20) - cx))
        sy = int(round(rng.uniform(10, h - 10) - cy))
        delay = round(rng.uniform(0.0, 1.15), 2)
        dot_elems.append(
            f'<circle class="d" cx="{cx}" cy="{cy}" r="{r}" fill="{col}" '
            f'style="--x:{sx}px;--y:{sy}px;--d:{delay}s"/>'
        )

    portrait_uri = b64_webp(assets_dir / "portrait.webp")

    # 3 looping phrases as "> phrase" with blinking cursor
    phrase_elems = []
    for idx, phr in enumerate(phrases[:3]):
        safe_phr = esc(f"> {phr}")
        cls = f"phr p{idx}"
        phr_size = fit_font_size(f"> {phr} _", left_max_w - 28, 17.0, 11.5, avg_char_ratio=0.58)
        phrase_elems.append(
            f'<text class="{cls}" x="72" y="392" font-size="{phr_size}">{safe_phr}'
            f'<tspan class="cursor" fill="#FF2020"> _</tspan></text>'
        )

    # Dynamic pill width so @username never overflows the border
    pill_w = max(128, round(48 + len(cfg["username"]) * 8.6, 1))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{esc(name)} hero banner">
  <title>{esc(name)} — Animated Crimson Dot Portrait Hero</title>
  <defs>
    {ambient_defs("hero")}
    <clipPath id="hero-card-clip">
      <rect x="0" y="0" width="{w}" height="{h}" rx="20"/>
    </clipPath>
    <clipPath id="portrait-clip">
      <rect x="{portrait_x}" y="{portrait_y}" width="{portrait_sz}" height="{portrait_sz}" rx="12"/>
    </clipPath>
    <linearGradient id="sweep-grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0"/>
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="portrait-aura" cx="50%" cy="46%" r="50%">
      <stop offset="0%" stop-color="#E50914" stop-opacity="0.28"/>
      <stop offset="65%" stop-color="#8B0000" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="#8B0000" stop-opacity="0"/>
    </radialGradient>
    <style>
      {ambient_css()}
      .txt {{ font-family: {FONT_STACK}; }}
      .mono {{ font-family: {MONO_STACK}; }}
      .ch {{ fill-opacity: 0; animation: typeIn 0.08s linear forwards; }}
      @keyframes typeIn {{ to {{ fill-opacity: 1; }} }}

      .d {{
        opacity: 0;
        transform: translate(var(--x), var(--y));
        animation: flyIn 1.9s cubic-bezier(0.22, 1, 0.36, 1) var(--d) forwards;
      }}
      @keyframes flyIn {{
        0% {{ opacity: 0; transform: translate(var(--x), var(--y)) scale(1.4); }}
        18% {{ opacity: 0.92; }}
        82% {{ opacity: 0.95; transform: translate(0px, 0px) scale(1); }}
        100% {{ opacity: 0.14; transform: translate(0px, 0px) scale(1); }}
      }}

      .portrait-final {{
        opacity: 0;
        animation: fadePortrait 1.05s ease-out 2.55s forwards;
      }}
      @keyframes fadePortrait {{
        0% {{ opacity: 0; transform: scale(0.992); }}
        100% {{ opacity: 1; transform: scale(1); }}
      }}

      .sweep {{
        opacity: 0;
        transform: translateX(-260px) skewX(-20deg);
        animation: lightSweep 1.35s ease-in-out 3.15s forwards;
      }}
      @keyframes lightSweep {{
        0% {{ opacity: 0; transform: translateX(-260px) skewX(-20deg); }}
        30% {{ opacity: 1; }}
        100% {{ opacity: 0; transform: translateX(520px) skewX(-20deg); }}
      }}

      .accent-line {{
        stroke-dasharray: 120;
        stroke-dashoffset: 120;
        animation: drawLine 0.9s ease-out 1.4s forwards;
      }}
      @keyframes drawLine {{ to {{ stroke-dashoffset: 0; }} }}

      .pill {{
        opacity: 0;
        animation: fadeUp 0.6s ease-out 0.2s forwards;
      }}
      .term-box {{
        opacity: 0;
        animation: fadeUp 0.65s ease-out {max(2.6, loop_start - 0.8):.2f}s forwards;
      }}
      @keyframes fadeUp {{
        from {{ opacity: 0; transform: translateY(8px); }}
        to {{ opacity: 1; transform: translateY(0); }}
      }}

      .phr {{
        font-family: {MONO_STACK};
        fill: #FFFFFF;
        opacity: 0;
      }}
      .p0 {{ animation: cycle0 12s ease-in-out {loop_start}s infinite; }}
      .p1 {{ animation: cycle1 12s ease-in-out {loop_start}s infinite; }}
      .p2 {{ animation: cycle2 12s ease-in-out {loop_start}s infinite; }}
      @keyframes cycle0 {{
        0%, 29% {{ opacity: 1; }}
        33%, 96% {{ opacity: 0; }}
        100% {{ opacity: 1; }}
      }}
      @keyframes cycle1 {{
        0%, 30% {{ opacity: 0; }}
        34%, 62% {{ opacity: 1; }}
        66%, 100% {{ opacity: 0; }}
      }}
      @keyframes cycle2 {{
        0%, 63% {{ opacity: 0; }}
        67%, 96% {{ opacity: 1; }}
        100% {{ opacity: 0; }}
      }}
      .cursor {{ animation: blink 0.95s step-end infinite; }}
      @keyframes blink {{ 0%, 49% {{ opacity: 1; }} 50%, 100% {{ opacity: 0; }} }}
    </style>
  </defs>

  <g clip-path="url(#hero-card-clip)">
    {ambient_backdrop(w, h, "hero", seed=11, radius=20)}

    <!-- Soft ambient glow behind portrait -->
    <circle cx="{portrait_x + portrait_sz/2:.0f}" cy="{portrait_y + portrait_sz*0.48:.0f}" r="228" fill="url(#portrait-aura)"/>

    <!-- Intro scatter -> fly-in dot cloud ({len(dot_elems)} circles) -->
    <g>{''.join(dot_elems)}</g>

    <!-- Final glowing hex-dot portrait + soft light sweep -->
    <g clip-path="url(#portrait-clip)">
      <image class="portrait-final" href="{portrait_uri}" x="{portrait_x}" y="{portrait_y}" width="{portrait_sz}" height="{portrait_sz}" preserveAspectRatio="xMidYMax meet"/>
      <rect class="sweep" x="{portrait_x}" y="{portrait_y}" width="180" height="{portrait_sz}" fill="url(#sweep-grad)"/>
    </g>

    <!-- Left column copy -->
    <g class="pill">
      <rect x="56" y="64" width="{pill_w}" height="26" rx="13" fill="#E50914" fill-opacity="0.11" stroke="#E50914" stroke-opacity="0.32"/>
      <circle cx="72" cy="77" r="3.5" fill="#E50914" filter="url(#hero-glow)"/>
      <text class="txt" x="83" y="81" font-size="11" letter-spacing="1.4" fill="#FFFFFF" font-weight="600">@{esc(cfg['username'])}</text>
    </g>

    <text class="txt" x="56" y="132" font-size="15" font-weight="600" letter-spacing="3.8" fill="#E50914">{hi_tspans}</text>

    <text class="txt" x="56" y="{198 - (56 - name_size)*0.22:.1f}" font-size="{name_size}" font-weight="700" fill="#FFFFFF" filter="url(#hero-glow)">{name_tspans}</text>

    <line class="accent-line" x1="56" y1="220" x2="176" y2="220" stroke="#E50914" stroke-width="2.5" stroke-linecap="round"/>

    <text class="txt" x="56" y="256" font-size="{role_size}" font-weight="600" fill="#BDBDBD">{role_tspans}</text>
    <text class="txt" x="56" y="288" font-size="{extra_size}" font-weight="400" fill="#BDBDBD">{extra_tspans}</text>
    <text class="txt" x="56" y="320" font-size="{tag_size}" font-weight="400" fill="#BDBDBD">{tag_tspans}</text>

    <!-- Looping phrase terminal pill -->
    <g class="term-box">
      <rect x="56" y="362" width="430" height="46" rx="12" fill="#ffffff" fill-opacity="0.045" stroke="#E50914" stroke-opacity="0.22"/>
      {''.join(phrase_elems)}
    </g>

    <text class="mono" x="56" y="442" font-size="11" fill="#BDBDBD" letter-spacing="0.8">CRIMSON DOT MATRIX · PURE CSS SVG</text>
  </g>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


# ---------------------------------------------------------------------------
# Section Headers, Divider, Footer
# ---------------------------------------------------------------------------
def build_header_svg(title: str, subtitle: str, out_path: Path, prefix: str) -> None:
    w, h = 1000, 72
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{esc(title)} section header">
  <title>{esc(title)}</title>
  <defs>
    {ambient_defs(prefix)}
    <style>
      {ambient_css()}
      .txt {{ font-family: {FONT_STACK}; }}
      .pulse {{ animation: softPulse 2.8s ease-in-out infinite; }}
      @keyframes softPulse {{ 0%, 100% {{ opacity: 0.65; r: 4.5; }} 50% {{ opacity: 1; r: 6; }} }}
    </style>
  </defs>
  {ambient_backdrop(w, h, prefix, seed=hash(title) % 999, radius=14)}
  <circle class="pulse" cx="38" cy="36" r="5" fill="#E50914" filter="url(#{prefix}-glow)"/>
  <text class="txt" x="58" y="43" font-size="22" font-weight="700" fill="#FFFFFF" letter-spacing="0.6" filter="url(#{prefix}-glow)">{esc(title)}</text>
  <text class="txt" x="{w - 30}" y="41" text-anchor="end" font-size="12" fill="#BDBDBD" letter-spacing="1.8">{esc(subtitle)}</text>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


def build_divider_svg(out_path: Path) -> None:
    w, h = 1000, 36
    dots = []
    for i in range(41):
        x = 100 + i * 20
        dist = abs(i - 20) / 20.0
        r = round(2.8 * (1.0 - 0.65 * dist), 2)
        op = round(0.85 * (1.0 - 0.72 * dist), 2)
        delay = round(dist * 1.4, 2)
        dots.append(f'<circle class="dd" cx="{x}" cy="18" r="{r}" fill="#E50914" fill-opacity="{op}" style="animation-delay:{delay}s"/>')
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Section divider">
  <title>Divider</title>
  <defs>
    <filter id="div-glow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.5" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <style>
      .dd {{ animation: wave 3.2s ease-in-out infinite; }}
      @keyframes wave {{ 0%, 100% {{ opacity: 0.35; }} 50% {{ opacity: 1; }} }}
    </style>
  </defs>
  <g filter="url(#div-glow)">{''.join(dots)}</g>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


def build_footer_svg(cfg: dict, data: dict, out_path: Path) -> None:
    w, h = 1000, 84
    updated = format_date(data.get("fetched_at"))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Profile footer">
  <title>{esc(cfg['name'])} Footer</title>
  <defs>
    {ambient_defs("ftr")}
    <style>
      {ambient_css()}
      .txt {{ font-family: {FONT_STACK}; }}
    </style>
  </defs>
  {ambient_backdrop(w, h, "ftr", seed=97, radius=16)}
  <text class="txt" x="500" y="38" text-anchor="middle" font-size="14" font-weight="600" fill="#FFFFFF" filter="url(#ftr-glow)">{esc(cfg['name'])} · @{esc(cfg['username'])}</text>
  <text class="txt" x="500" y="60" text-anchor="middle" font-size="11.5" fill="#BDBDBD">Built with pure CSS-animated SVG · Data refreshed {esc(updated)}</text>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


# ---------------------------------------------------------------------------
# Section 2: About (1000 x 540) — Swinging ID Card + Repo Cards
# ---------------------------------------------------------------------------
def build_about_svg(cfg: dict, data: dict, assets_dir: Path, out_path: Path) -> None:
    w, h = 1000, 540
    face_uri = b64_webp(assets_dir / "face.webp")

    user_id = data["user"].get("id", 0)
    card_name = cfg["name"]
    card_role = cfg["role"]
    card_extra = cfg["extra"]
    name_fs = fit_font_size(card_name, 224.0, 24.0, 11.5, avg_char_ratio=0.58)
    # Wrap long role onto 2 lines inside the ID card so it stays crisp and readable
    role_lines = wrap_lines(card_role, max_chars=34, max_lines=2)
    role_fs = fit_font_size(max(role_lines, key=len) if role_lines else card_role, 222.0, 13.0, 10.0, avg_char_ratio=0.56)
    extra_fs = fit_font_size(card_extra, 222.0, 11.5, 9.0, avg_char_ratio=0.55)

    # Deterministic dot/bar barcode from user ID
    rng = random.Random(int(user_id) or 1234)
    bars = []
    bx = 82
    while bx < 268:
        bw = rng.choice([2, 3, 5])
        bh = rng.choice([22, 26, 26])
        op = rng.uniform(0.45, 0.92)
        bars.append(f'<rect x="{bx}" y="424" width="{bw}" height="{bh}" rx="1" fill="#FFFFFF" fill-opacity="{op:.2f}"/>')
        bx += bw + rng.choice([2, 3, 4])

    # Own public non-fork repos (max 4, already sorted most-starred first)
    repos = data["repos"][:4]
    overrides = cfg.get("repo_descriptions_override", {})
    repo_cards = []
    if not repos:
        repo_cards.append(
            f'<rect x="370" y="96" width="584" height="120" rx="16" fill="#ffffff" fill-opacity="0.04" stroke="#E50914" stroke-opacity="0.18"/>'
            f'<text class="txt" x="662" y="162" text-anchor="middle" font-size="14" fill="#BDBDBD">No public non-fork repositories found.</text>'
        )
    else:
        card_x = 370
        card_w = 584
        card_h = 104 if len(repos) <= 3 else 98
        gap = 16
        total_h = len(repos) * card_h + (len(repos) - 1) * gap
        start_y = max(56, int((h - total_h) / 2))

        for i, r in enumerate(repos):
            cy = start_y + i * (card_h + gap)
            rname = r["name"]
            rdesc = r["description"] or overrides.get(rname, "") or "No description provided."
            rdesc_lines = wrap_lines(rdesc, max_chars=82, max_lines=2)
            lang = r["language"] or "—"
            lang_col = CHART_COLORS[0] if lang == "TypeScript" else (CHART_COLORS[1] if lang == "Python" else CHART_COLORS[2])
            pushed = format_date(r.get("pushed_at"))
            delay = round(0.18 + i * 0.14, 2)

            desc_svg = "".join(
                f'<text class="txt" x="{card_x + 56}" y="{cy + 56 + li*16}" font-size="12.5" fill="#BDBDBD">{esc(line)}</text>'
                for li, line in enumerate(rdesc_lines)
            )
            meta_y = cy + card_h - 18
            repo_cards.append(f"""
    <g class="repo-card" style="animation-delay:{delay}s">
      <rect x="{card_x}" y="{cy}" width="{card_w}" height="{card_h}" rx="16" fill="#ffffff" fill-opacity="0.045" stroke="#E50914" stroke-opacity="0.22"/>
      <rect x="{card_x + 18}" y="{cy + 18}" width="26" height="26" rx="8" fill="#E50914" fill-opacity="0.14" stroke="#E50914" stroke-opacity="0.30"/>
      <circle cx="{card_x + 31}" cy="{cy + 31}" r="5" fill="#FF2020" filter="url(#abt-glow)"/>
      <text class="txt" x="{card_x + 56}" y="{cy + 35}" font-size="16" font-weight="700" fill="#FFFFFF">{esc(rname)}</text>
      {desc_svg}
      <circle cx="{card_x + 62}" cy="{meta_y - 4}" r="4.5" fill="{lang_col}"/>
      <text class="txt" x="{card_x + 73}" y="{meta_y}" font-size="11.5" fill="#BDBDBD">{esc(lang)}</text>
      <text class="mono" x="{card_x + 210}" y="{meta_y}" font-size="11.5" fill="#E50914">★ {r['stars']}</text>
      <text class="mono" x="{card_x + 286}" y="{meta_y}" font-size="11.5" fill="#E50914">⑂ {r['forks']}</text>
      <text class="txt" x="{card_x + card_w - 20}" y="{meta_y}" text-anchor="end" font-size="11" fill="#BDBDBD">Updated {esc(pushed)}</text>
    </g>""")

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="About {esc(card_name)} and public repositories">
  <title>About {esc(card_name)} — ID Card &amp; Repositories</title>
  <defs>
    {ambient_defs("abt")}
    <clipPath id="face-clip">
      <circle cx="175" cy="212" r="66"/>
    </clipPath>
    <linearGradient id="lanyard-grad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#8B0000"/>
      <stop offset="100%" stop-color="#BDBDBD"/>
    </linearGradient>
    <linearGradient id="card-grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#191919" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="#101010" stop-opacity="0.96"/>
    </linearGradient>
    <style>
      {ambient_css()}
      .txt {{ font-family: {FONT_STACK}; }}
      .mono {{ font-family: {MONO_STACK}; }}
      .lanyard-swing {{
        transform-origin: 175px 0px;
        animation: swing 6.2s ease-in-out infinite;
      }}
      @keyframes swing {{
        0%, 100% {{ transform: rotate(-1.8deg); }}
        50% {{ transform: rotate(1.8deg); }}
      }}
      .repo-card {{
        opacity: 0;
        animation: cardIn 0.7s ease-out forwards;
      }}
      @keyframes cardIn {{
        from {{ opacity: 0; transform: translateX(14px); }}
        to {{ opacity: 1; transform: translateX(0); }}
      }}
    </style>
  </defs>

  {ambient_backdrop(w, h, "abt", seed=29, radius=20)}

  <!-- Subtle column label for repos -->
  <text class="mono" x="374" y="42" font-size="11" fill="#BDBDBD" letter-spacing="2">OWN PUBLIC REPOSITORIES ({len(data['repos'])})</text>

  <!-- Swinging ID Card on Lanyard -->
  <g class="lanyard-swing">
    <!-- Lanyard strap -->
    <path d="M 157 0 L 169 86 L 181 86 L 193 0 Z" fill="url(#lanyard-grad)" opacity="0.88"/>
    <rect x="161" y="84" width="28" height="14" rx="4" fill="#BDBDBD"/>
    <rect x="167" y="96" width="16" height="22" rx="4" fill="#8B0000" stroke="#FFFFFF" stroke-width="1"/>

    <!-- ID Card body -->
    <rect x="44" y="110" width="262" height="386" rx="22" fill="url(#card-grad)" stroke="#E50914" stroke-opacity="0.38" stroke-width="1.5"/>
    <!-- Card slot cutout -->
    <rect x="152" y="122" width="46" height="10" rx="5" fill="#080808" stroke="#E50914" stroke-opacity="0.28"/>

    <!-- Headshot glow ring -->
    <circle cx="175" cy="212" r="71" fill="none" stroke="#E50914" stroke-opacity="0.55" stroke-width="2" filter="url(#abt-glow)"/>
    <image href="{face_uri}" x="109" y="146" width="132" height="132" clip-path="url(#face-clip)" preserveAspectRatio="xMidYMid slice"/>

    <!-- Identity details -->
    <text class="txt" x="175" y="314" text-anchor="middle" font-size="{name_fs}" font-weight="700" fill="#FFFFFF" filter="url(#abt-glow)">{esc(card_name)}</text>
    <text class="mono" x="175" y="336" text-anchor="middle" font-size="11.5" fill="#E50914">@{esc(cfg['username'])}</text>
    {"".join(f'<text class="txt" x="175" y="{360 + li*15}" text-anchor="middle" font-size="{role_fs}" font-weight="500" fill="#FFFFFF">{esc(ln)}</text>' for li, ln in enumerate(role_lines))}
    <text class="txt" x="175" y="{360 + max(len(role_lines),1)*15 + 8}" text-anchor="middle" font-size="{extra_fs}" fill="#BDBDBD">{esc(card_extra)}</text>

    <line x1="78" y1="404" x2="272" y2="404" stroke="#E50914" stroke-opacity="0.22"/>
    <g>{''.join(bars)}</g>
    <text class="mono" x="175" y="472" text-anchor="middle" font-size="10.5" letter-spacing="2" fill="#BDBDBD">ID // {user_id}</text>
  </g>

  <!-- Right side repo cards -->
  <g>{''.join(repo_cards)}</g>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


# ---------------------------------------------------------------------------
# Section 3: GitHub Stats (1000 x 680) — Tiles, 2 Line Charts, 2 Donuts
# ---------------------------------------------------------------------------
def build_line_chart_svg(
    title: str,
    subtitle: str,
    series: list[dict],
    x: float,
    y: float,
    w: float,
    h: float,
    color: str,
    delay: float,
) -> str:
    pad_l, pad_r, pad_t, pad_b = 46, 20, 56, 36
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b
    px0, py0 = x + pad_l, y + pad_t

    vals = [int(d["count"]) for d in series]
    max_val = max(vals) if vals else 0
    y_top = max(4, int(math.ceil(max_val * 1.25))) if max_val > 0 else 4
    n = len(vals)

    pts = []
    for i, v in enumerate(vals):
        cx = px0 + (i / max(n - 1, 1)) * pw
        cy = py0 + ph - (v / y_top) * ph
        pts.append((cx, cy))

    path_d = " ".join(("M" if i == 0 else "L") + f" {px:.1f} {py:.1f}" for i, (px, py) in enumerate(pts))
    area_d = f"{path_d} L {pts[-1][0]:.1f} {py0+ph:.1f} L {pts[0][0]:.1f} {py0+ph:.1f} Z" if pts else ""

    # Estimate path length for draw-in animation
    path_len = 0.0
    for i in range(1, len(pts)):
        path_len += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
    path_len = max(10.0, path_len + 10.0)

    # Grid lines & y labels
    grid = []
    for k in range(3):
        frac = k / 2.0
        gy = py0 + ph - frac * ph
        gv = int(round(frac * y_top))
        grid.append(f'<line x1="{px0:.1f}" y1="{gy:.1f}" x2="{px0+pw:.1f}" y2="{gy:.1f}" stroke="#E50914" stroke-opacity="0.12" stroke-dasharray="3 4"/>')
        grid.append(f'<text class="mono" x="{px0-8:.1f}" y="{gy+3.5:.1f}" text-anchor="end" font-size="10" fill="#BDBDBD">{gv}</text>')

    first_lbl = series[0]["date"][5:] if series else ""
    mid_lbl = series[len(series) // 2]["date"][5:] if series else ""
    last_lbl = series[-1]["date"][5:] if series else ""

    dots = []
    for (cx, cy), v in zip(pts, vals):
        if v > 0:
            dots.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.4" fill="{color}" stroke="#080808" stroke-width="1.2"/>')

    return f"""
  <g>
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#ffffff" fill-opacity="0.045" stroke="#E50914" stroke-opacity="0.20"/>
    <text class="txt" x="{x+20}" y="{y+26}" font-size="14" font-weight="700" fill="#FFFFFF">{esc(title)}</text>
    <text class="txt" x="{x+w-18}" y="{y+26}" text-anchor="end" font-size="11" fill="#BDBDBD">{esc(subtitle)}</text>
    {''.join(grid)}
    <path d="{area_d}" fill="{color}" fill-opacity="0.10"/>
    <path class="draw-line" d="{path_d}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"
          stroke-dasharray="{path_len:.1f}" stroke-dashoffset="{path_len:.1f}" style="animation-delay:{delay}s"/>
    {''.join(dots)}
    <text class="mono" x="{px0:.1f}" y="{py0+ph+18:.1f}" font-size="9.5" fill="#BDBDBD">{esc(first_lbl)}</text>
    <text class="mono" x="{px0+pw/2:.1f}" y="{py0+ph+18:.1f}" text-anchor="middle" font-size="9.5" fill="#BDBDBD">{esc(mid_lbl)}</text>
    <text class="mono" x="{px0+pw:.1f}" y="{py0+ph+18:.1f}" text-anchor="end" font-size="9.5" fill="#BDBDBD">{esc(last_lbl)}</text>
  </g>"""


def build_donut_svg(
    title: str,
    subtitle: str,
    segments: list[tuple[str, float, str, str]],
    empty_label: str,
    x: float,
    y: float,
    w: float,
    h: float,
    delay: float,
) -> str:
    """Build a donut chart with 3 colour-blind-safe colours and clean legend."""
    cx, cy, r = x + 108, y + h / 2 + 12, 62
    circ = 2.0 * math.pi * r
    total = sum(v for _, v, _, _ in segments)

    rings = []
    if total <= 0:
        rings.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#E50914" stroke-opacity="0.16" stroke-width="20"/>')
        rings.append(f'<text class="txt" x="{cx}" y="{cy+4}" text-anchor="middle" font-size="11.5" fill="#BDBDBD">{esc(empty_label)}</text>')
    else:
        offset = 0.0
        for idx, (label, val, col, _) in enumerate(segments):
            frac = val / total
            seg_len = max(1.0, frac * circ)
            rings.append(
                f'<circle class="donut-seg" cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="20" '
                f'stroke-dasharray="{seg_len:.2f} {circ:.2f}" stroke-dashoffset="{-offset:.2f}" '
                f'transform="rotate(-90 {cx} {cy})" style="animation-delay:{delay + idx*0.18:.2f}s"/>'
            )
            offset += seg_len
        rings.append(f'<text class="txt" x="{cx}" y="{cy-2}" text-anchor="middle" font-size="16" font-weight="700" fill="#FFFFFF">{len(segments)}</text>')
        rings.append(f'<text class="txt" x="{cx}" y="{cy+14}" text-anchor="middle" font-size="9.5" fill="#BDBDBD">GROUPS</text>')

    legend = []
    lx = x + 206
    ly0 = y + 86
    for idx, (label, val, col, val_txt) in enumerate(segments[:4]):
        ly = ly0 + idx * 36
        pct = f"{(val / total * 100):.1f}%" if total > 0 else "0.0%"
        legend.append(f'<rect x="{lx}" y="{ly-10}" width="11" height="11" rx="3" fill="{col}"/>')
        legend.append(f'<text class="txt" x="{lx+20}" y="{ly}" font-size="12.5" font-weight="600" fill="#FFFFFF">{esc(label)}</text>')
        legend.append(f'<text class="mono" x="{x+w-20}" y="{ly}" text-anchor="end" font-size="11.5" fill="#E50914">{esc(pct)}</text>')
        legend.append(f'<text class="mono" x="{lx+20}" y="{ly+15}" font-size="10.2" fill="#BDBDBD">{esc(val_txt)}</text>')

    if not legend:
        legend.append(f'<text class="txt" x="{lx}" y="{ly0+16}" font-size="12" fill="#BDBDBD">{esc(empty_label)}</text>')

    return f"""
  <g>
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#ffffff" fill-opacity="0.045" stroke="#E50914" stroke-opacity="0.20"/>
    <text class="txt" x="{x+20}" y="{y+26}" font-size="14" font-weight="700" fill="#FFFFFF">{esc(title)}</text>
    <text class="txt" x="{x+w-18}" y="{y+26}" text-anchor="end" font-size="11" fill="#BDBDBD">{esc(subtitle)}</text>
    {''.join(rings)}
    {''.join(legend)}
  </g>"""


def build_stats_svg(cfg: dict, data: dict, out_path: Path) -> None:
    w, h = 1000, 680
    st = data["stats"]

    tiles = [
        ("STARS", st["stars"], CHART_COLORS[1]),
        ("FORKS", st["forks"], CHART_COLORS[2]),
        ("FOLLOWERS", st["followers"], "#BDBDBD"),
        ("CONTRIBS (1Y)", st["contributions_year"], CHART_COLORS[0]),
        ("PUBLIC REPOS", st["repos"], "#E50914"),
    ]
    tile_elems = []
    tw, th, tgap = 176, 92, 16
    tx0 = 28
    for i, (label, val, accent) in enumerate(tiles):
        tx = tx0 + i * (tw + tgap)
        tile_elems.append(f"""
    <g class="tile" style="animation-delay:{0.12 + i*0.09:.2f}s">
      <rect x="{tx}" y="30" width="{tw}" height="{th}" rx="16" fill="#ffffff" fill-opacity="0.05" stroke="#E50914" stroke-opacity="0.22"/>
      <rect x="{tx+20}" y="30" width="{tw-40}" height="2.5" rx="1.2" fill="{accent}" fill-opacity="0.82"/>
      <text class="txt" x="{tx+tw/2:.1f}" y="76" text-anchor="middle" font-size="30" font-weight="700" fill="#FFFFFF" filter="url(#st-glow)">{val:,}</text>
      <text class="mono" x="{tx+tw/2:.1f}" y="102" text-anchor="middle" font-size="10.5" letter-spacing="1.4" fill="#BDBDBD">{esc(label)}</text>
    </g>""")

    # Two line charts (last 30 days)
    c30 = data["last_30_contributions"]
    f30 = data["last_30_forks"]
    c30_sum = sum(d["count"] for d in c30)
    chart_left = build_line_chart_svg(
        "Daily Contributions",
        f"Last 30 days · {c30_sum} total",
        c30,
        28, 146, 462, 232,
        CHART_COLORS[0],
        0.55,
    )
    chart_right = build_line_chart_svg(
        "Cumulative Forks",
        f"Last 30 days · {st['forks']} total",
        f30,
        510, 146, 462, 232,
        CHART_COLORS[2],
        0.85,
    )

    # Donut 1: Languages by bytes (grouped into 3 colour-blind-safe slices)
    langs_items = list(data.get("languages_bytes", {}).items())
    lang_segments = []
    if langs_items:
        top2 = langs_items[:2]
        rest_bytes = sum(v for _, v in langs_items[2:])
        for idx, (lname, lbytes) in enumerate(top2):
            lang_segments.append((lname, float(lbytes), CHART_COLORS[idx], format_bytes(lbytes)))
        if rest_bytes > 0:
            other_names = ", ".join(k for k, _ in langs_items[2:5])
            if len(langs_items) > 5:
                other_names += "…"
            lang_segments.append(("Other", float(rest_bytes), CHART_COLORS[2], f"{format_bytes(rest_bytes)} ({other_names})"))

    donut_left = build_donut_svg(
        "Languages by Bytes",
        "All public non-fork repos",
        lang_segments,
        "No code bytes",
        28, 402, 462, 242,
        1.1,
    )

    # Donut 2: Stars by repo
    star_repos = [r for r in data["repos"] if r["stars"] > 0]
    star_segments = []
    if star_repos:
        top2s = star_repos[:2]
        rest_stars = sum(r["stars"] for r in star_repos[2:])
        for idx, r in enumerate(top2s):
            star_segments.append((r["name"], float(r["stars"]), CHART_COLORS[idx], f"{r['stars']} stars"))
        if rest_stars > 0:
            star_segments.append(("Other repos", float(rest_stars), CHART_COLORS[2], f"{rest_stars} stars"))
    else:
        for idx, r in enumerate(data["repos"][:3]):
            star_segments.append((r["name"], 0.0, CHART_COLORS[idx], "0 stars"))

    donut_right = build_donut_svg(
        "Stars by Repo",
        f"{st['stars']} total stars",
        star_segments,
        "0 stars yet",
        510, 402, 462, 242,
        1.3,
    )

    # Note: honest caption indicating data source
    src_label = "GitHub GraphQL API" if data.get("source") == "graphql" else "GitHub Public REST API & calendar"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="GitHub stats for {esc(cfg['username'])}">
  <title>{esc(cfg['name'])} — GitHub Stats</title>
  <defs>
    {ambient_defs("st")}
    <style>
      {ambient_css()}
      .txt {{ font-family: {FONT_STACK}; }}
      .mono {{ font-family: {MONO_STACK}; }}
      .tile {{ opacity: 0; animation: tileIn 0.65s ease-out forwards; }}
      @keyframes tileIn {{
        from {{ opacity: 0; transform: translateY(10px); }}
        to {{ opacity: 1; transform: translateY(0); }}
      }}
      .draw-line {{ animation: drawChart 1.6s cubic-bezier(0.22, 1, 0.36, 1) forwards; }}
      @keyframes drawChart {{ to {{ stroke-dashoffset: 0; }} }}
      .donut-seg {{ opacity: 0; animation: segFade 0.8s ease-out forwards; }}
      @keyframes segFade {{ to {{ opacity: 1; }} }}
    </style>
  </defs>
  {ambient_backdrop(w, h, "st", seed=53, radius=20)}
  <g>{''.join(tile_elems)}</g>
  {chart_left}
  {chart_right}
  {donut_left}
  {donut_right}
  <text class="mono" x="500" y="664" text-anchor="middle" font-size="10" fill="#BDBDBD">SOURCE: {esc(src_label)} · FETCHED {esc(format_date(data.get('fetched_at')))}</text>
</svg>"""
    out_path.write_text(svg, encoding="utf-8")


# ---------------------------------------------------------------------------
# README.md and daily GitHub Action
# ---------------------------------------------------------------------------
def build_readme(cfg: dict, out_path: Path) -> None:
    v = cfg.get("cache_ver", cfg.get("theme_name", "v2"))
    badges = []
    for label, url, color in cfg["links"]:
        safe_lbl = label.replace(" ", "%20")
        img_url = f"https://img.shields.io/badge/{safe_lbl}-{color}?style=for-the-badge&amp;labelColor=101010&amp;logoColor=FFFFFF"
        badges.append(f'  <a href="{esc(url)}"><img src="{img_url}" alt="{esc(label)}"></a>')

    readme = f"""<div align="center">

<img src="assets/hero.svg?v={v}" width="100%" alt="{esc(cfg['name'])} animated black and red dot-matrix hero portrait">

<img src="assets/header-about.svg?v={v}" width="100%" alt="About and Repositories section header">

<img src="assets/about.svg?v={v}" width="100%" alt="{esc(cfg['name'])} swinging ID card and public repositories">

<img src="assets/divider.svg?v={v}" width="100%" alt="Decorative glowing dot divider">

<img src="assets/header-stats.svg?v={v}" width="100%" alt="GitHub Stats section header">

<img src="assets/stats.svg?v={v}" width="100%" alt="GitHub statistics, contribution charts, and language breakdown for {esc(cfg['username'])}">

<p>
{chr(10).join(badges)}
</p>

<img src="assets/footer.svg?v={v}" width="100%" alt="{esc(cfg['name'])} profile footer">

</div>
"""
    out_path.write_text(readme, encoding="utf-8")


def build_workflow(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    yml = """name: Update Animated Profile README

on:
  schedule:
    - cron: "17 3 * * *"
  workflow_dispatch:

permissions:
  contents: write

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install dependencies
        run: |
          python3 -m venv .venv
          .venv/bin/pip install --upgrade pip
          .venv/bin/pip install pillow numpy scipy

      - name: Refetch GitHub data and rebuild SVGs
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: .venv/bin/python build.py

      - name: Commit updated README and assets
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add README.md assets/ data/
          git diff --cached --quiet || (git commit -m "chore: refresh animated profile README" && git push)
"""
    out_path.write_text(yml, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build animated GitHub profile README.")
    parser.add_argument("--name", default=None, help="Override display name (useful for stress-testing long names)")
    parser.add_argument("--role", default=None, help="Override role line (useful for stress-testing long roles)")
    parser.add_argument("--extra", default=None, help="Override extra line")
    parser.add_argument("--out-dir", default=None, help="Override output directory (default: repo root)")
    parser.add_argument("--offline", action="store_true", help="Reuse cached data/github_data.json")
    args = parser.parse_args()

    cfg = dict(DEFAULT_CONFIG)
    if args.name is not None:
        cfg["name"] = args.name
    if args.role is not None:
        cfg["role"] = args.role
    if args.extra is not None:
        cfg["extra"] = args.extra

    out_root = Path(args.out_dir) if args.out_dir else ROOT
    assets_dir = out_root / "assets"
    data_cache = ROOT / "data" / "github_data.json"

    # Build portrait assets (reuse from root/assets if --offline and already generated)
    need_portrait = not (
        (args.offline or out_root != ROOT)
        and (ROOT / "assets" / "portrait.webp").exists()
        and (ROOT / "assets" / "face.webp").exists()
        and (ROOT / "assets" / "intro_dots.json").exists()
    )
    if need_portrait:
        info = build_portrait_assets(ROOT / "me.jpg", assets_dir, theme_rgb=cfg["theme_rgb"])
        print(f"Portrait built: {info['dots_count']} intro dots")
        src_assets = assets_dir
    else:
        src_assets = ROOT / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)

    # Fetch GitHub data (always use cached data if --offline)
    data = fetch_github_data(cfg["username"], data_cache, offline=args.offline)
    print(f"GitHub data loaded via {data['source']}: {data['stats']}")

    # Generate all SVGs
    build_hero_svg(cfg, src_assets, assets_dir / "hero.svg")
    build_header_svg("About & Projects", "ID CARD · PUBLIC REPOS", assets_dir / "header-about.svg", "ha")
    build_about_svg(cfg, data, src_assets, assets_dir / "about.svg")
    build_divider_svg(assets_dir / "divider.svg")
    build_header_svg("GitHub Stats", "LIVE ACTIVITY · 30 DAYS", assets_dir / "header-stats.svg", "hs")
    build_stats_svg(cfg, data, assets_dir / "stats.svg")
    build_footer_svg(cfg, data, assets_dir / "footer.svg")

    if out_root == ROOT:
        build_readme(cfg, out_root / "README.md")
        build_workflow(out_root / ".github" / "workflows" / "update-readme.yml")

    print(f"All assets written to {assets_dir}")


if __name__ == "__main__":
    main()
