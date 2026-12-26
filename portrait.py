"""Portrait cutout and hex-dot renderer for APWebX GitHub Profile README."""
from __future__ import annotations

import json
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage


def load_upper_body_crop(img_path: Path) -> tuple[Image.Image, Image.Image]:
    """Load me.jpg and return (portrait_crop, face_crop)."""
    im = Image.open(img_path).convert("RGB")
    w, h = im.size
    # Upper-body portrait crop centered on the person (head + shoulders + torso)
    # Coordinates derived from visual inspection of me.jpg
    x0, y0 = int(w * 0.23), int(h * 0.16)
    x1, y1 = int(w * 0.74), int(h * 0.62)
    portrait_crop = im.crop((x0, y0, x1, y1))

    # Tight face/head crop for the ID card
    fx0, fy0 = int(w * 0.35), int(h * 0.19)
    fx1, fy1 = int(w * 0.59), int(h * 0.365)
    face_crop = im.crop((fx0, fy0, fx1, fy1))
    # Make face crop square
    fw, fh = face_crop.size
    side = max(fw, fh)
    cx, cy = (fx0 + fx1) // 2, (fy0 + fy1) // 2
    sq_x0 = max(0, cx - side // 2)
    sq_y0 = max(0, cy - side // 2)
    sq_x1 = min(w, sq_x0 + side)
    sq_y1 = min(h, sq_y0 + side)
    face_crop = im.crop((sq_x0, sq_y0, sq_x1, sq_y1))
    return portrait_crop, face_crop


def segment_subject(crop: Image.Image) -> np.ndarray:
    """Segment the person from the green foliage (left) and white pillar (right).

    Uses color-space thresholds + spatial prior + connected-component cleanup +
    hole filling + morphological edge smoothing.
    Returns a float32 alpha mask in [0, 1].
    """
    # Work at a clean intermediate resolution for fast, smooth morphology
    target_w = 560
    aspect = crop.height / crop.width
    target_h = int(round(target_w * aspect))
    small = crop.resize((target_w, target_h), Image.Resampling.LANCZOS)
    arr = np.asarray(small, dtype=np.float32)

    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    sat = (mx - mn) / (mx + 1e-5)

    # Normalized coordinates
    yy, xx = np.mgrid[0:target_h, 0:target_w].astype(np.float32)
    nx = xx / max(target_w - 1, 1)
    ny = yy / max(target_h - 1, 1)

    # 1. Green foliage background (left & behind person)
    is_foliage = (
        ((g - r) > 5.0) & ((g - b) > 9.0)
    ) | (
        ((g - r) > 1.0) & ((g - b) > 15.0) & (luma > 28.0)
    ) | (
        # Dark shadowed green leaves on the left side of the subject
        (nx < 0.40) & ((g - r) >= 1.5) & ((g - b) >= 4.0) & (luma < 85.0)
    ) | (
        # Specific shadowed leaf pockets hugging the left side of head & waist
        (nx < 0.340) & (ny < 0.31) & (luma < 70.0) & (sat < 0.45)
    ) | (
        (nx < 0.28) & (ny > 0.46) & (ny < 0.74) & ((g - b) >= 3.0) & (luma < 80.0)
    )
    # Also catch very dark shadowed leaf gaps on the far left edge
    is_far_left_bg = nx < (0.175 + 0.10 * np.clip(1.0 - ny * 1.35, 0.0, 1.0))

    # 2. Bright white/cream pillar & bright sky background
    is_white_pillar = (luma > 168.0) & (sat < 0.24)
    # Slightly softer threshold for shaded pillar grooves on the right side
    is_right_pillar_groove = (nx > 0.60) & (luma > 125.0) & (sat < 0.16)
    is_upper_right_bg = (nx > 0.58) & (ny < 0.36) & (luma > 110.0) & (sat < 0.22)
    # Bright neutral patch immediately right of neck/shoulder (white pillar)
    is_bright_neutral = (luma > 195.0) & (sat < 0.32)

    # 3. Skin protection (warm tones inside the face/arm region so highlights aren't lost)
    is_skin = (
        (r > g + 8.0) & (g > b + 6.0) & (r > 60.0) & (sat > 0.14) & (sat < 0.72)
        & (nx > 0.12) & (nx < 0.85)
    )

    # 4. Spatial silhouette envelope (generous upper-body arch)
    # Head sits near nx=0.465, ny=0.21; shoulders widen downwards
    head_dist = ((nx - 0.475) / 0.145) ** 2 + ((ny - 0.215) / 0.175) ** 2
    in_head_zone = head_dist <= 1.0
    # Torso widens from neck to waist
    torso_left = 0.20 + 0.10 * np.clip((0.46 - ny) / 0.16, 0.0, 1.0)
    torso_right = 0.88
    in_torso_zone = (ny >= 0.32) & (nx >= torso_left) & (nx <= torso_right)
    in_envelope = in_head_zone | in_torso_zone | (
        (ny >= 0.24) & (ny <= 0.42) & (nx >= 0.33) & (nx <= 0.69)
    )

    # Trim the tiny leftover leaf speck hugging bottom-left forearm
    is_left_bottom_speck = (nx < 0.195) & (ny > 0.72)

    # Combine background mask
    bg = (
        is_foliage
        | is_far_left_bg
        | is_white_pillar
        | is_right_pillar_groove
        | is_upper_right_bg
        | is_bright_neutral
        | is_left_bottom_speck
    ) & (~is_skin)

    # Dark hair/beard protection right inside the head zone
    is_dark_hair = (luma < 55.0) & (sat < 0.28) & (head_dist < 0.82) & (nx > 0.345)
    fg = (in_envelope & (~bg)) | is_dark_hair

    # Exclude small stray green/bright bits near top-left of head
    # Morphological open to remove tiny specks
    fg = ndimage.binary_opening(fg, structure=np.ones((5, 5)))
    # Keep only the largest connected component (the person)
    labeled, ncomp = ndimage.label(fg)
    if ncomp > 0:
        sizes = ndimage.sum(fg, labeled, range(1, ncomp + 1))
        main_label = int(np.argmax(sizes)) + 1
        fg = labeled == main_label

    # Fill internal holes (e.g. shirt logo, specular skin highlights, buttons)
    fg = ndimage.binary_fill_holes(fg)

    # Gentle close then open to smooth ragged foliage edges
    fg = ndimage.binary_closing(fg, structure=np.ones((7, 7)))
    fg = ndimage.binary_opening(fg, structure=np.ones((5, 5)))
    fg = ndimage.binary_fill_holes(fg)

    # Smooth feathering on the alpha edge
    alpha = ndimage.gaussian_filter(fg.astype(np.float32), sigma=2.0)
    alpha = np.clip((alpha - 0.12) / 0.76, 0.0, 1.0)

    # Softly fade out the bottom edge so the bust floats dreamily in the hero card
    bottom_fade = np.clip((1.0 - ny) / 0.14, 0.0, 1.0) ** 1.4
    alpha *= bottom_fade

    return alpha


def theme_colorize(rgb: np.ndarray, theme_rgb: tuple[int, int, int]) -> np.ndarray:
    """Blend photo RGB with primary red theme while keeping facial contrast crisp on deep black."""
    r = rgb[..., 0] / 255.0
    g = rgb[..., 1] / 255.0
    b = rgb[..., 2] / 255.0
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    # Lift shadows gently so dark shirt/hair dots stay readable on #080808
    luma_lifted = np.power(np.clip(luma, 0.0, 1.0), 0.78)
    luma_lifted = 0.10 + 0.90 * luma_lifted

    tr, tg, tb = [c / 255.0 for c in theme_rgb]
    # Rich crimson-red + crisp white highlight blend with subtle natural warmth
    tinted_r = 0.42 * r + 0.58 * (0.28 * tr + 0.95 * luma_lifted * tr + 0.22 * (luma_lifted ** 1.4))
    tinted_g = 0.34 * g + 0.66 * (0.04 * tg + 0.16 * luma_lifted + 0.26 * (luma_lifted ** 2.2))
    tinted_b = 0.34 * b + 0.66 * (0.04 * tb + 0.14 * luma_lifted + 0.24 * (luma_lifted ** 2.2))

    out = np.stack([tinted_r, tinted_g, tinted_b], axis=-1)
    out = np.clip(out * 1.12 + np.array([0.08, 0.01, 0.01]), 0.0, 1.0)
    return (out * 255.0).astype(np.uint8)


def render_hex_dot_portrait(
    crop: Image.Image,
    alpha: np.ndarray,
    out_size: tuple[int, int] = (460, 460),
    spacing: float = 5.4,
    theme_rgb: tuple[int, int, int] = (200, 182, 255),
) -> Image.Image:
    """Redraw cutout subject as soft glowing dots on a hex grid with bloom & rim glow."""
    ow, oh = out_size
    # Resize crop & alpha to fit inside out_size preserving aspect ratio
    cw, ch = crop.size
    scale = min((ow * 0.94) / cw, (oh * 0.98) / ch)
    nw, nh = int(round(cw * scale)), int(round(ch * scale))
    ox = (ow - nw) // 2
    oy = oh - nh  # anchor near bottom so bust sits gracefully

    resized_rgb = np.asarray(crop.resize((nw, nh), Image.Resampling.LANCZOS), dtype=np.float32)
    alpha_img = Image.fromarray((alpha * 255.0).astype(np.uint8), mode="L").resize((nw, nh), Image.Resampling.LANCZOS)
    resized_a = np.asarray(alpha_img, dtype=np.float32) / 255.0

    # Place onto full canvas
    canvas_rgb = np.zeros((oh, ow, 3), dtype=np.float32)
    canvas_a = np.zeros((oh, ow), dtype=np.float32)
    canvas_rgb[oy:oy + nh, ox:ox + nw] = resized_rgb
    canvas_a[oy:oy + nh, ox:ox + nw] = resized_a

    # Rim glow mask: outer edge of the alpha silhouette
    dilated = ndimage.gaussian_filter(canvas_a, sigma=7.0)
    eroded = ndimage.gaussian_filter(canvas_a, sigma=2.2)
    rim = np.clip((dilated - eroded * 0.72) * 1.9, 0.0, 1.0)

    colored = theme_colorize(canvas_rgb, theme_rgb)

    # Render dots at 2x resolution for ultra-crisp antialiased circles
    ss = 2
    dot_layer = Image.new("RGBA", (ow * ss, oh * ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(dot_layer)

    row_step = spacing * math.sqrt(3) / 2.0
    row = 0
    y = spacing / 2.0
    while y < oh:
        x_offset = (spacing / 2.0) if (row % 2 == 1) else 0.0
        x = spacing / 2.0 + x_offset
        while x < ow:
            ix = min(ow - 1, max(0, int(round(x))))
            iy = min(oh - 1, max(0, int(round(y))))
            a_val = float(canvas_a[iy, ix])
            if a_val > 0.08:
                cr, cg, cb = int(colored[iy, ix, 0]), int(colored[iy, ix, 1]), int(colored[iy, ix, 2])
                luma = (0.299 * cr + 0.587 * cg + 0.114 * cb) / 255.0
                radius = spacing * (0.16 + 0.30 * luma) * (0.55 + 0.45 * a_val)
                rad_ss = radius * ss
                cx_ss, cy_ss = x * ss, y * ss
                dot_alpha = int(min(255, max(0, 245 * a_val * (0.42 + 0.58 * luma))))
                draw.ellipse(
                    (cx_ss - rad_ss, cy_ss - rad_ss, cx_ss + rad_ss, cy_ss + rad_ss),
                    fill=(cr, cg, cb, dot_alpha),
                )
            x += spacing
        y += row_step
        row += 1

    dots_final = dot_layer.resize((ow, oh), Image.Resampling.LANCZOS)

    # Soft bloom around the dots
    bloom = dots_final.filter(ImageFilter.GaussianBlur(radius=6.5))
    bloom_arr = np.asarray(bloom, dtype=np.float32)
    bloom_arr[..., 3] *= 0.42
    bloom = Image.fromarray(np.clip(bloom_arr, 0, 255).astype(np.uint8), mode="RGBA")

    # Crimson/neon-red rim glow halo behind the subject
    rim_rgba = np.zeros((oh, ow, 4), dtype=np.uint8)
    rim_rgba[..., 0] = 255
    rim_rgba[..., 1] = 32
    rim_rgba[..., 2] = 32
    rim_rgba[..., 3] = np.clip(rim * 110.0, 0, 255).astype(np.uint8)
    rim_layer = Image.fromarray(rim_rgba, mode="RGBA").filter(ImageFilter.GaussianBlur(radius=5.5))

    # Composite: rim glow -> bloom -> sharp dots
    out = Image.new("RGBA", (ow, oh), (0, 0, 0, 0))
    out = Image.alpha_composite(out, rim_layer)
    out = Image.alpha_composite(out, bloom)
    out = Image.alpha_composite(out, dots_final)
    return out


def sample_intro_dots(
    crop: Image.Image,
    alpha: np.ndarray,
    box_w: int = 440,
    box_h: int = 460,
    spacing: float = 5.9,
    theme_rgb: tuple[int, int, int] = (200, 182, 255),
    target_min: int = 3600,
    target_max: int = 7200,
) -> list[tuple[float, float, float, str]]:
    """Sample coarser hex-grid dots for the hero SVG fly-in animation.

    Returns list of (x, y, r, '#rrggbb') in local portrait coordinates.
    """
    cw, ch = crop.size
    scale = min((box_w * 0.94) / cw, (box_h * 0.98) / ch)
    nw, nh = int(round(cw * scale)), int(round(ch * scale))
    ox = (box_w - nw) // 2
    oy = box_h - nh

    resized_rgb = np.asarray(crop.resize((nw, nh), Image.Resampling.LANCZOS), dtype=np.float32)
    alpha_img = Image.fromarray((alpha * 255.0).astype(np.uint8), mode="L").resize((nw, nh), Image.Resampling.LANCZOS)
    resized_a = np.asarray(alpha_img, dtype=np.float32) / 255.0

    canvas_rgb = np.zeros((box_h, box_w, 3), dtype=np.float32)
    canvas_a = np.zeros((box_h, box_w), dtype=np.float32)
    canvas_rgb[oy:oy + nh, ox:ox + nw] = resized_rgb
    canvas_a[oy:oy + nh, ox:ox + nw] = resized_a
    colored = theme_colorize(canvas_rgb, theme_rgb)

    dots: list[tuple[float, float, float, str]] = []
    row_step = spacing * math.sqrt(3) / 2.0
    row = 0
    y = spacing / 2.0
    while y < box_h:
        x_offset = (spacing / 2.0) if (row % 2 == 1) else 0.0
        x = spacing / 2.0 + x_offset
        while x < box_w:
            ix = min(box_w - 1, max(0, int(round(x))))
            iy = min(box_h - 1, max(0, int(round(y))))
            a_val = float(canvas_a[iy, ix])
            if a_val > 0.22:
                cr, cg, cb = int(colored[iy, ix, 0]), int(colored[iy, ix, 1]), int(colored[iy, ix, 2])
                luma = (0.299 * cr + 0.587 * cg + 0.114 * cb) / 255.0
                r = round(spacing * (0.19 + 0.24 * luma), 1)
                dots.append((round(x, 1), round(y, 1), r, f"#{cr:02x}{cg:02x}{cb:02x}"))
            x += spacing
        y += row_step
        row += 1

    # Adjust if slightly outside target range
    if len(dots) > target_max:
        step = len(dots) / target_max
        dots = [dots[int(i * step)] for i in range(target_max)]
    return dots


def build_portrait_assets(src_path: Path, assets_dir: Path, theme_rgb: tuple[int, int, int] = (229, 9, 20)) -> dict:
    """Create portrait.webp, face.webp, and intro_dots.json in assets_dir."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    portrait_crop, face_crop = load_upper_body_crop(src_path)
    alpha = segment_subject(portrait_crop)

    # Save debug cutout on deep black so we can visually inspect mask quality
    dbg = portrait_crop.resize((alpha.shape[1], alpha.shape[0]), Image.Resampling.LANCZOS).convert("RGBA")
    dbg_a = Image.fromarray((alpha * 255.0).astype(np.uint8), mode="L")
    dbg.putalpha(dbg_a)
    bg_dbg = Image.new("RGBA", dbg.size, (8, 8, 8, 255))
    bg_dbg = Image.alpha_composite(bg_dbg, dbg)
    bg_dbg.save(assets_dir / "_debug_cutout.png")

    # Render full hex-dot portrait
    dot_portrait = render_hex_dot_portrait(portrait_crop, alpha, out_size=(460, 460), spacing=4.2, theme_rgb=theme_rgb)
    dot_portrait.save(assets_dir / "portrait.webp", format="WEBP", quality=88, method=6)

    # Save crisp lightly-tinted headshot for ID card
    face_resized = face_crop.resize((220, 220), Image.Resampling.LANCZOS)
    face_arr = np.asarray(face_resized, dtype=np.float32)
    face_tinted = np.clip(face_arr * 0.94 + np.array(theme_rgb) * 0.06, 0, 255).astype(np.uint8)
    face_out = Image.fromarray(face_tinted, mode="RGB")
    face_out.save(assets_dir / "face.webp", format="WEBP", quality=86, method=6)

    # Intro dots (coarser hex grid for hero scatter->fly-in; >= 3,000, compact for <2.5MB SVG)
    dots = sample_intro_dots(portrait_crop, alpha, box_w=460, box_h=460, spacing=3.95, theme_rgb=theme_rgb, target_min=3600, target_max=5600)
    (assets_dir / "intro_dots.json").write_text(json.dumps(dots, separators=(",", ":")), encoding="utf-8")

    return {
        "portrait_path": str(assets_dir / "portrait.webp"),
        "face_path": str(assets_dir / "face.webp"),
        "dots_count": len(dots),
    }


if __name__ == "__main__":
    root = Path(__file__).parent
    info = build_portrait_assets(root / "me.jpg", root / "assets")
    print(json.dumps(info, indent=2))
