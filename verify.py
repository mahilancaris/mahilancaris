#!/usr/bin/env python3
"""Automated verification + headless Chrome screenshotter for the animated README."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).parent
ASSETS = ROOT / "assets"
SHOTS = ROOT / "_screenshots"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def check_svgs() -> list[str]:
    errors = []
    svg_files = sorted(ASSETS.glob("*.svg"))
    if not svg_files:
        return ["No SVG files found in assets/"]

    forbidden_tags = ["animate", "animatetransform", "animatemotion", "script"]
    placeholders = ["lorem ipsum", "todo", "fixme", "your_name", "your-username", "example.com", "placeholder"]

    print("=== SVG Validation ===")
    for p in svg_files:
        size_bytes = p.stat().st_size
        size_kb = size_bytes / 1024.0
        txt = p.read_text(encoding="utf-8")
        print(f"  {p.name:20s} {size_kb:8.1f} KB")

        if size_bytes >= 2.5 * 1024 * 1024:
            errors.append(f"{p.name}: exceeds 2.5 MB ({size_kb:.1f} KB)")

        # Parse as XML
        try:
            root = ET.fromstring(txt)
        except ET.ParseError as e:
            errors.append(f"{p.name}: XML parse error: {e}")
            continue

        # Check forbidden elements
        for elem in root.iter():
            local = elem.tag.split("}")[-1].lower()
            if local in forbidden_tags:
                errors.append(f"{p.name}: forbidden element <{local}>")

        # Check external URLs (ignore the SVG XML namespace itself)
        cleaned = txt.replace('xmlns="http://www.w3.org/2000/svg"', "")
        if re.search(r"https?://", cleaned, re.IGNORECASE):
            errors.append(f"{p.name}: contains external URL")

        # Check placeholder text
        low = txt.lower()
        for ph in placeholders:
            if ph in low:
                errors.append(f"{p.name}: contains placeholder text '{ph}'")

        # Check <title>
        if not any(el.tag.split("}")[-1].lower() == "title" for el in root.iter()):
            errors.append(f"{p.name}: missing <title>")

    # Hero-specific checks
    hero_txt = (ASSETS / "hero.svg").read_text(encoding="utf-8")
    intro_circles = len(re.findall(r'<circle class="d" ', hero_txt))
    name_tspans = re.findall(r'<text class="txt" x="56" y="[^"]+" font-size="[^"]+" font-weight="700" fill="#FFFFFF"[^>]*>(.*?)</text>', hero_txt, re.S)
    expected_name = "Mahilan Christy"
    tspan_count = len(re.findall(r'<tspan class="ch"', name_tspans[0])) if name_tspans else 0
    print(f"\n  Hero intro circles: {intro_circles} (need >= 3000)")
    print(f"  Hero name <tspan> count: {tspan_count} (expected {len(expected_name)})")
    if intro_circles < 3000:
        errors.append(f"hero.svg: only {intro_circles} intro circles (need >= 3000)")
    if tspan_count != len(expected_name):
        errors.append(f"hero.svg: expected {len(expected_name)} name <tspan>s, got {tspan_count}")

    # Stats & repo data match check
    data = json.loads((ROOT / "data" / "github_data.json").read_text(encoding="utf-8"))
    stats_txt = (ASSETS / "stats.svg").read_text(encoding="utf-8")
    for k, v in data["stats"].items():
        if f">{v:,}</text>" not in stats_txt:
            errors.append(f"stats.svg: missing exact stat {k}={v}")

    about_txt = (ASSETS / "about.svg").read_text(encoding="utf-8")
    for r in data["repos"][:4]:
        if r["name"] not in about_txt:
            errors.append(f"about.svg: missing repo '{r['name']}'")

    # README local image existence check
    readme_txt = (ROOT / "README.md").read_text(encoding="utf-8")
    local_imgs = re.findall(r'src="(assets/[^"?]+)', readme_txt)
    print(f"  README local images: {len(local_imgs)}")
    for rel in local_imgs:
        if not (ROOT / rel).exists():
            errors.append(f"README.md: missing image {rel}")

    return errors


def screenshot_svg(svg_path: Path, png_path: Path, width: int, height: int, pause_ms: int = 9000) -> None:
    """Render SVG inside a minimal HTML wrapper with CSS animations paused at pause_ms."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    svg_content = svg_path.read_text(encoding="utf-8")
    html_doc = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  html, body {{
    margin: 0;
    padding: 0;
    background: #0b0714;
    width: {width}px;
    height: {height}px;
    overflow: hidden;
  }}
  svg {{
    display: block;
    width: {width}px;
    height: {height}px;
  }}
</style>
</head>
<body>
{svg_content}
<script>
  // Jump all CSS animations to completed state (9s) and pause
  document.addEventListener('DOMContentLoaded', () => {{
    try {{
      for (const anim of document.getAnimations({{ subtree: true }})) {{
        anim.pause();
        anim.currentTime = {pause_ms};
      }}
    }} catch (e) {{}}
  }});
</script>
</body>
</html>"""
    html_path = SHOTS / (svg_path.stem + ".html")
    html_path.write_text(html_doc, encoding="utf-8")
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        f"--virtual-time-budget=2000",
        f"--screenshot={png_path}",
        html_path.as_uri(),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"  Screenshot: {png_path.name} ({width}x{height})")


def main() -> None:
    errors = check_svgs()
    if errors:
        print("\nFAILURES:")
        for e in errors:
            print("  -", e)
        sys.exit(1)
    print("\nALL AUTOMATED CHECKS PASSED!")

    # Build long-name & long-role stress-test variant
    test_dir = ROOT / "_test_long"
    subprocess.run([
        sys.executable, str(ROOT / "build.py"),
        "--offline",
        "--name", "Alexandria P. WebX-Vanderbilt III",
        "--role", "Principal Full-Stack Infrastructure & Distributed Systems Architect",
        "--extra", "APWebX Technologies · Northern Province, Sri Lanka",
        "--out-dir", str(test_dir),
    ], check=True)

    print("\n=== Headless Chrome Screenshots (paused at 9s) ===")
    shots = [
        (ASSETS / "hero.svg", SHOTS / "hero.png", 1000, 480),
        (ASSETS / "about.svg", SHOTS / "about.png", 1000, 540),
        (ASSETS / "stats.svg", SHOTS / "stats.png", 1000, 680),
        (ASSETS / "header-about.svg", SHOTS / "header-about.png", 1000, 72),
        (ASSETS / "header-stats.svg", SHOTS / "header-stats.png", 1000, 72),
        (ASSETS / "footer.svg", SHOTS / "footer.png", 1000, 84),
        (test_dir / "assets" / "hero.svg", SHOTS / "hero_long_test.png", 1000, 480),
        (test_dir / "assets" / "about.svg", SHOTS / "about_long_test.png", 1000, 540),
    ]
    for src, dst, w, h in shots:
        screenshot_svg(src, dst, w, h, pause_ms=9000)

    print("\nDone!")


if __name__ == "__main__":
    main()
