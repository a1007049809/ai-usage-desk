"""角落圆形用量悬浮窗：MagSafe 充电环质感，点击切换客户端。"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import Menu

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from active_client import PROVIDER_LABELS, detect_active_provider
from config_manager import load_config, save_config
from providers import ProviderResult, fetch_one, list_saved_accounts, parse_account_id

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

# 逐像素透明（UpdateLayeredWindow）；不再用色键，避免切割感与白边
SCALE = 8  # 超采样，圆环边缘更顺
WS_EX_LAYERED = 0x00080000
GWL_EXSTYLE = -20
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0


class _POINT(ctypes.Structure):
    _fields_ = (("x", ctypes.c_long), ("y", ctypes.c_long))


class _SIZE(ctypes.Structure):
    _fields_ = (("cx", ctypes.c_long), ("cy", ctypes.c_long))


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = (
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    )


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = (
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_ushort),
        ("biBitCount", ctypes.c_ushort),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    )


class _BITMAPINFO(ctypes.Structure):
    _fields_ = (("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3))

# MagSafe 风格：浅底友好（白墙纸不露黑灰）
THEMES: dict[str, dict[str, str]] = {
    "green": {
        "track": "#C8E6D0",
        "accent": "#1DB954",
        "glow": "#34E06A",
        "text": "#0B3D1C",
        "muted": "#2F7A48",
        "label": "#1DB954",
        "label_muted": "#3A8F58",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "cyan": {
        "track": "#C5E4EA",
        "accent": "#00B7C9",
        "glow": "#4DE8F5",
        "text": "#0A3A42",
        "muted": "#2F7A88",
        "label": "#00A8BA",
        "label_muted": "#2F8A98",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "blue": {
        "track": "#C9D8F0",
        "accent": "#0A84FF",
        "glow": "#5AB0FF",
        "text": "#0A2A58",
        "muted": "#3A6AA0",
        "label": "#0A84FF",
        "label_muted": "#3A78C0",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "teal": {
        "track": "#C5E4F0",
        "accent": "#20B4E8",
        "glow": "#64D2FF",
        "text": "#0A3A4C",
        "muted": "#2F7A98",
        "label": "#20B4E8",
        "label_muted": "#3A8AB0",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "mint": {
        "track": "#C5E8E4",
        "accent": "#2BB8B0",
        "glow": "#66D4CF",
        "text": "#0A3A38",
        "muted": "#2F7A74",
        "label": "#2BB8B0",
        "label_muted": "#3A9088",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "lime": {
        "track": "#D8E8C0",
        "accent": "#7CB800",
        "glow": "#A8E10C",
        "text": "#2A3A08",
        "muted": "#5A7A20",
        "label": "#6AA800",
        "label_muted": "#5A8820",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "indigo": {
        "track": "#D0D0EC",
        "accent": "#5E5CE6",
        "glow": "#8E8CFF",
        "text": "#1A1A58",
        "muted": "#4A4AA0",
        "label": "#5E5CE6",
        "label_muted": "#5A5AC0",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "purple": {
        "track": "#E0D0EC",
        "accent": "#BF5AF2",
        "glow": "#D78CFF",
        "text": "#3A0A58",
        "muted": "#7A3AA0",
        "label": "#A84AD8",
        "label_muted": "#8A4AB0",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "pink": {
        "track": "#F0D0D8",
        "accent": "#FF375F",
        "glow": "#FF7A96",
        "text": "#580A20",
        "muted": "#A03050",
        "label": "#E02050",
        "label_muted": "#C04068",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "coral": {
        "track": "#F0D8D0",
        "accent": "#FF6B4A",
        "glow": "#FF9B82",
        "text": "#582010",
        "muted": "#A04830",
        "label": "#E85838",
        "label_muted": "#C06048",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "orange": {
        "track": "#F0E0C8",
        "accent": "#FF9500",
        "glow": "#FFC46B",
        "text": "#583008",
        "muted": "#A06820",
        "label": "#E88800",
        "label_muted": "#C07820",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "yellow": {
        "track": "#F0EAC8",
        "accent": "#E6B800",
        "glow": "#FFE66B",
        "text": "#4A4008",
        "muted": "#8A7820",
        "label": "#C9A000",
        "label_muted": "#A08820",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "gold": {
        "track": "#EAE0C8",
        "accent": "#C9A24A",
        "glow": "#E8C27A",
        "text": "#4A3A18",
        "muted": "#8A7030",
        "label": "#B89040",
        "label_muted": "#987838",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "red": {
        "track": "#F0D0D0",
        "accent": "#FF453A",
        "glow": "#FF7B73",
        "text": "#580A08",
        "muted": "#A03028",
        "label": "#E83830",
        "label_muted": "#C04840",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
    "white": {
        "track": "#E5E5EA",
        "accent": "#3A3A3C",
        "glow": "#8E8E93",
        "text": "#1C1C1E",
        "muted": "#636366",
        "label": "#3A3A3C",
        "label_muted": "#636366",
        "orange": "#FF9F0A",
        "red": "#FF453A",
    },
}

THEME_LABELS = {
    "green": "苹果绿",
    "cyan": "青色",
    "blue": "蓝色",
    "teal": "天蓝",
    "mint": "薄荷绿",
    "lime": "荧光绿",
    "indigo": "靛蓝",
    "purple": "紫色",
    "pink": "粉色",
    "coral": "珊瑚",
    "orange": "橙色",
    "yellow": "黄色",
    "gold": "金色",
    "red": "红色",
    "white": "银色",
}

PROVIDER_ORDER = ("cursor", "grokbot", "antigravity")
DISPLAY = {
    "cursor": "Cursor",
    "grokbot": "Grok Bot",
    "antigravity": "Antigravity",
}

RING = 96  # 稍大一点，弧线更顺
OPACITY_STEP = 0.05  # 5% 一档；实心 + 透明 = 100%
OPACITY_MIN = 0.05
OPACITY_MAX = 1.0

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


# Win11 DWM：去掉系统圆角框/描边（否则桌面上看见一圈方块线）
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND = 1
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE


def _hide_window_frame(hwnd: int) -> None:
    """隐去窗口系统边框与圆角描边，只留内容本身。"""
    try:
        dwm = ctypes.windll.dwmapi
        corner = ctypes.c_int(DWMWCP_DONOTROUND)
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), 4)
        border = ctypes.c_uint(DWMWA_COLOR_NONE)
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border), 4)
    except Exception:
        pass


def _short_reset(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return "—"
    t = t.replace("后重置", "").replace("已到重置时间", "已重置")
    return t


def _hex(s: str) -> tuple[int, int, int]:
    s = s.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _ring_color(theme: dict[str, str], used: float, ok: bool) -> str:
    if not ok:
        return theme["red"]
    if used >= 90:
        return theme["red"]
    if used >= 70:
        return theme["orange"]
    return theme["accent"]


def _font(size: int, *, bold: bool = False, chinese: bool = False) -> ImageFont.ImageFont:
    key = ("c" if chinese else "e", "b" if bold else "r", size)
    cached = _FONT_CACHE.get(key)  # type: ignore[arg-type]
    if cached is not None:
        return cached
    fonts = Path(r"C:\Windows\Fonts")
    if chinese:
        candidates = ["msyhbd.ttc" if bold else "msyh.ttc", "segoeuib.ttf" if bold else "segoeui.ttf"]
    elif bold:
        candidates = ["seguisb.ttf", "segoeuib.ttf", "segoeui.ttf"]
    else:
        candidates = ["segoeui.ttf", "seguisb.ttf"]
    font: ImageFont.ImageFont
    for name in candidates:
        path = fonts / name
        if path.exists():
            try:
                font = ImageFont.truetype(str(path), size)
                _FONT_CACHE[key] = font  # type: ignore[index]
                return font
            except Exception:
                continue
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font  # type: ignore[index]
    return font


def _resize_rgba(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """预乘 alpha 再缩放，边缘干净无黑边/白边。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    if img.size == size:
        return img
    r, g, b, a = img.split()
    r = ImageChops.multiply(r, a)
    g = ImageChops.multiply(g, a)
    b = ImageChops.multiply(b, a)
    rgb = Image.merge("RGB", (r, g, b)).resize(size, Image.Resampling.LANCZOS)
    a2 = a.resize(size, Image.Resampling.LANCZOS)
    r2, g2, b2 = rgb.split()
    rp, gp, bp, ap = r2.load(), g2.load(), b2.load(), a2.load()
    w, h = size
    for y in range(h):
        for x in range(w):
            av = ap[x, y]
            if av <= 0:
                rp[x, y] = gp[x, y] = bp[x, y] = 0
            elif av < 255:
                rp[x, y] = min(255, (rp[x, y] * 255) // av)
                gp[x, y] = min(255, (gp[x, y] * 255) // av)
                bp[x, y] = min(255, (bp[x, y] * 255) // av)
    return Image.merge("RGBA", (r2, g2, b2, a2))


def _glow_keep_hue(img: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    """模糊后强制 RGB 为纯主题色，半透明也不会发灰发黑。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    _r, _g, _b, a = img.split()
    solid = Image.new("RGB", img.size, rgb)
    sr, sg, sb = solid.split()
    return Image.merge("RGBA", (sr, sg, sb, a))


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))  # type: ignore[return-value]


def _donut_mask(s: int, cx: float, cy: float, radius: float, stroke: float) -> Image.Image:
    """整圈圆环遮罩：椭圆差集，缩放后边缘更顺。"""
    m = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(m)
    half = stroke / 2.0
    d.ellipse((cx - radius - half, cy - radius - half, cx + radius + half, cy + radius + half), fill=255)
    inner = max(0.5, radius - half)
    d.ellipse((cx - inner, cy - inner, cx + inner, cy + inner), fill=0)
    return m


def _arc_donut_mask(
    s: int,
    cx: float,
    cy: float,
    radius: float,
    stroke: float,
    extent_deg: float,
) -> Image.Image:
    """进度弧遮罩：限制在圆环描边内，圆角端点。"""
    if abs(extent_deg) < 0.05:
        return Image.new("L", (s, s), 0)
    donut = _donut_mask(s, cx, cy, radius, stroke)
    pie = Image.new("L", (s, s), 0)
    rout = radius + stroke / 2.0 + 2.0
    ImageDraw.Draw(pie).pieslice(
        (cx - rout, cy - rout, cx + rout, cy + rout),
        -90.0,
        -90.0 + extent_deg,
        fill=255,
    )
    mask = ImageChops.multiply(donut, pie)
    # 圆角端盖（仍在环宽内）
    half = stroke / 2.0
    cap = Image.new("L", (s, s), 0)
    cd = ImageDraw.Draw(cap)
    for ang in (0.0, extent_deg):
        a = math.radians(-90.0 + ang)
        x = cx + radius * math.cos(a)
        y = cy + radius * math.sin(a)
        cd.ellipse((x - half, y - half, x + half, y + half), fill=255)
    cap = ImageChops.multiply(cap, donut)
    return ImageChops.lighter(mask, cap)


def _colorize_mask(mask: Image.Image, rgb: tuple[int, int, int], alpha_scale: float = 1.0) -> Image.Image:
    a = mask if mask.mode == "L" else mask.convert("L")
    if alpha_scale != 1.0:
        a = a.point(lambda p: int(p * alpha_scale))
    solid = Image.new("RGB", mask.size, rgb)
    r, g, b = solid.split()
    return Image.merge("RGBA", (r, g, b, a))


TextItem = tuple[tuple[float, float], str, ImageFont.ImageFont, tuple[int, int, int]] | tuple[
    tuple[float, float], str, ImageFont.ImageFont, tuple[int, int, int], str
]


def _text_anchor(item: TextItem) -> str:
    return item[4] if len(item) >= 5 else "lt"  # type: ignore[misc]


def _text_layer_dual(
    size: tuple[int, int],
    items: list[TextItem],
    shadow_radius: float,
) -> Image.Image:
    """黑白墙纸都清晰：软黑影衬白底，主题色实心字衬黑底；锁色去白边。"""
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for item in items:
        (x, y), content, font, _fill = item[0], item[1], item[2], item[3]
        anchor = _text_anchor(item)
        sd.text(
            (x + shadow_radius * 0.2, y + shadow_radius * 0.3),
            content,
            font=font,
            fill=(0, 0, 0, 255),
            anchor=anchor,
        )
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sd.text(
                (x + dx * 0.35 * shadow_radius, y + dy * 0.35 * shadow_radius),
                content,
                font=font,
                fill=(0, 0, 0, 255),
                anchor=anchor,
            )
    if shadow_radius > 0.4:
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=shadow_radius * 1.05))
        sr, sg, sb, sa = shadow.split()
        sa = sa.point(lambda p: int(p * 0.42))
        shadow = Image.merge("RGBA", (sr, sg, sb, sa))

    out = shadow
    by_color: dict[tuple[int, int, int], list[TextItem]] = {}
    for item in items:
        by_color.setdefault(item[3], []).append(item)
    for fill, group in by_color.items():
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        fd = ImageDraw.Draw(layer)
        for item in group:
            (x, y), content, font, _f = item[0], item[1], item[2], item[3]
            fd.text((x, y), content, font=font, fill=(*fill, 255), anchor=_text_anchor(item))
        layer = _glow_keep_hue(layer, fill)
        out = Image.alpha_composite(out, layer)
    return out


def _hwnd(root: tk.Tk) -> int:
    hwnd = int(root.winfo_id())
    parent = ctypes.windll.user32.GetParent(hwnd)
    return int(parent) if parent else hwnd


def _enable_layered(hwnd: int) -> None:
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)


def _push_layered(hwnd: int, img: Image.Image, x: int, y: int) -> None:
    """真正的逐像素 alpha，黑/白墙纸都不会切边、泛白边。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size
    if w <= 0 or h <= 0:
        return

    r, g, b, a = img.split()
    r = ImageChops.multiply(r, a)
    g = ImageChops.multiply(g, a)
    b = ImageChops.multiply(b, a)
    # Windows DIB：自下而上 BGRA
    bgra = Image.merge("RGBA", (b, g, r, a)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    data = bgra.tobytes()

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    bmi = _BITMAPINFO()
    ctypes.memset(ctypes.byref(bmi), 0, ctypes.sizeof(bmi))
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bmi.bmiHeader.biSizeImage = len(data)

    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not hbmp or not bits:
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)
        return
    ctypes.memmove(bits, data, len(data))
    old = gdi32.SelectObject(hdc_mem, hbmp)

    blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
    size = _SIZE(w, h)
    src = _POINT(0, 0)
    dst = _POINT(int(x), int(y))
    user32.UpdateLayeredWindow(
        hwnd,
        hdc_screen,
        ctypes.byref(dst),
        ctypes.byref(size),
        hdc_mem,
        ctypes.byref(src),
        0,
        ctypes.byref(blend),
        ULW_ALPHA,
    )

    gdi32.SelectObject(hdc_mem, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_screen)


def render_magsafe_ring(
    size: int,
    used: float,
    ok: bool,
    theme: dict[str, str],
    *,
    pressure: float | None = None,
) -> Image.Image:
    """MagSafe 环：圆环遮罩真 alpha，进度贴合环带；字无白边。

    used: 圆环填充与中心数字（Cursor/Grok=已用；Antigravity=剩余）
    pressure: 颜色告警用的实际已用%；默认等于 used
    """
    s = size * SCALE
    cx = cy = s / 2
    pad = int(8 * SCALE)

    accent_hex = _ring_color(theme, pressure if pressure is not None else used, ok)
    accent = _hex(accent_hex)
    glow = _hex(theme["glow"] if ok and used < 70 else accent_hex)
    track = _mix(accent, (110, 114, 122), 0.52)
    text_c = _mix(_hex(theme.get("label", theme["accent"])), (255, 255, 255), 0.08)

    stroke = max(7.5, size * 0.105) * SCALE
    ring_r = (s - pad * 2) / 2 - stroke / 2

    base = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    used_clamped = max(0.0, min(100.0, used)) if ok else 0.0
    extent = 360.0 * (used_clamped / 100.0)

    # 底轨：椭圆差集，再轻微模糊 → 缩放后无切割感
    track_m = _donut_mask(s, cx, cy, ring_r, stroke)
    track_soft = track_m.filter(ImageFilter.GaussianBlur(radius=0.55 * SCALE))
    base = Image.alpha_composite(base, _colorize_mask(track_soft, track, 0.55))
    base = Image.alpha_composite(base, _colorize_mask(track_m, track, 1.0))

    if extent > 0.4:
        # 光晕略宽但仍以环为中心，强度低，避免「鼓出圆环」
        glow_m = _arc_donut_mask(s, cx, cy, ring_r, stroke * 1.15, extent)
        glow_m = glow_m.filter(ImageFilter.GaussianBlur(radius=1.6 * SCALE))
        base = Image.alpha_composite(base, _colorize_mask(glow_m, glow, 0.35))

        core_m = _arc_donut_mask(s, cx, cy, ring_r, stroke, extent)
        base = Image.alpha_composite(base, _colorize_mask(core_m, accent, 1.0))

        hi = _mix(accent, (255, 255, 255), 0.36)
        hi_m = _arc_donut_mask(s, cx, cy, ring_r, max(2.0, stroke * 0.34), extent)
        base = Image.alpha_composite(base, _colorize_mask(hi_m, hi, 0.78))

    items: list[TextItem] = []
    if ok:
        num = f"{used_clamped:.0f}"
        # 单数字略放大，锚点居中对齐圆心
        f_num = _font(int(34 * SCALE), bold=True)
        items.append(((cx, cy), num, f_num, text_c, "mm"))
    else:
        f_num = _font(int(34 * SCALE), bold=True)
        items.append(((cx, cy), "!", f_num, _hex(theme["red"]), "mm"))

    text_layer = _text_layer_dual((s, s), items, shadow_radius=1.35 * SCALE)
    composed = Image.alpha_composite(base, text_layer)
    return _resize_rgba(composed, (size, size))


def render_caption(name: str, reset: str, theme: dict[str, str], max_width: int = RING) -> Image.Image:
    """黑白底都清晰：主题色字 + 软黑影，无白边。"""
    s = SCALE
    f_name = _font(int(13 * s), bold=True)
    f_reset = _font(int(12 * s), bold=True, chinese=True)

    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    nb = probe.textbbox((0, 0), name, font=f_name)
    rb = probe.textbbox((0, 0), reset, font=f_reset)
    nw, nh = nb[2] - nb[0], nb[3] - nb[1]
    rw, rh = rb[2] - rb[0], rb[3] - rb[1]

    pad_x = int(8 * s)
    pad_y = int(5 * s)
    gap = int(3 * s)
    w = max(nw, rw) + pad_x * 2
    h = nh + gap + rh + pad_y * 2

    label = _mix(_hex(theme.get("label", theme["accent"])), (255, 255, 255), 0.06)
    label_muted = _mix(_hex(theme.get("label_muted", theme["muted"])), (255, 255, 255), 0.04)

    items = [
        (((w - nw) / 2, pad_y - nb[1]), name, f_name, label),
        (((w - rw) / 2, pad_y + nh + gap - rb[1]), reset, f_reset, label_muted),
    ]
    img = _text_layer_dual((w, h), items, shadow_radius=1.4 * s)

    out_w = max(1, (w + s - 1) // s)
    out_h = max(1, (h + s - 1) // s)
    out = _resize_rgba(img, (out_w, out_h))
    if out_w > max_width:
        nh2 = max(1, int(round(out_h * max_width / out_w)))
        out = _resize_rgba(out, (max_width, nh2))
    return out


def compose_widget(
    theme: dict[str, str],
    *,
    used: float,
    ok: bool,
    name: str,
    reset: str,
    pressure: float | None = None,
) -> Image.Image:
    ring = render_magsafe_ring(RING, used, ok, theme, pressure=pressure)
    cap = render_caption(name, reset, theme)
    w = max(RING + 12, cap.size[0] + 16)
    h = RING + cap.size[1] + 14
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    canvas.alpha_composite(ring, ((w - RING) // 2, 4))
    canvas.alpha_composite(cap, ((w - cap.size[0]) // 2, RING + 6))
    return canvas


class AIUsageDeskApp:
    def __init__(self) -> None:
        self.config = load_config()
        ui = self.config.setdefault("ui", {})
        theme_id = str(ui.get("theme", "indigo"))
        # 旧版浅色主题名迁移
        if theme_id == "glass":
            theme_id = "cyan"
        if theme_id not in THEMES:
            theme_id = "indigo"
        self._theme_id = theme_id
        self._theme = THEMES[theme_id]

        always_on_top = bool(ui.get("always_on_top", True))
        ui["opacity"] = 1.0
        ui["always_on_top"] = always_on_top
        ui["theme"] = theme_id
        ui.pop("brightness", None)
        save_config(self.config)

        self.root = tk.Tk()
        self.root.title("AI 用量")
        self.root.overrideredirect(True)
        self.root.configure(bg="#000000")
        self.root.attributes("-topmost", always_on_top)

        self._drag_x = 0
        self._drag_y = 0
        self._dragging = False
        self._press_xy = (0, 0)
        self._refresh_job: str | None = None
        self._focus_job: str | None = None
        self._is_refreshing = False
        self._follow = bool(ui.get("follow_foreground", True))
        self._active = ui.get("last_provider") or "cursor"
        if self._active not in PROVIDER_ORDER:
            self._active = "cursor"
        self._account_id = str(ui.get("last_account_id") or self._active)
        pid, _ = parse_account_id(self._account_id)
        if pid in PROVIDER_ORDER:
            self._active = pid
        else:
            self._account_id = self._active
        self._cached: dict[str, ProviderResult] = {}
        self._used = 0.0
        self._pressure = 0.0
        self._ok = True
        self._name = DISPLAY.get(self._active, "—")
        self._reset = "读取中…"
        self._frame_w = RING + 12
        self._frame_h = RING + 40
        self._hwnd = 0
        self._refresh_seq = 0

        self.root.bind("<ButtonPress-1>", self._on_press)
        self.root.bind("<B1-Motion>", self._on_drag)
        self.root.bind("<ButtonRelease-1>", self._on_release)
        self.root.bind("<Button-3>", self._popup)
        self.root.bind("<Map>", lambda _e: self.root.after_idle(self._paint))

        self._build_menu()
        self._place_window()
        self.root.update_idletasks()
        self._hwnd = _hwnd(self.root)
        _enable_layered(self._hwnd)
        _hide_window_frame(self._hwnd)
        self._paint()
        self.refresh(force=True)
        self._poll_focus()

    def _build_menu(self) -> None:
        self._menu_xy = (0, 0)
        self._menu = Menu(self.root, tearoff=0)
        self._menu.add_command(label="刷新", command=lambda: self.refresh(force=True))
        self._client_menu = Menu(self._menu, tearoff=0)
        self._menu.add_cascade(label="切换客户端", menu=self._client_menu)
        self._menu.add_separator()
        theme_menu = Menu(self._menu, tearoff=0)
        for tid, label in THEME_LABELS.items():
            theme_menu.add_command(label=label, command=lambda t=tid: self._set_theme(t))
        self._menu.add_cascade(label="颜色", menu=theme_menu)
        self._menu.add_separator()
        self._menu.add_command(label="跟随前台：关", command=self._toggle_follow)
        self._menu.add_command(label="置顶：关", command=self._toggle_pin)
        self._menu.add_separator()
        self._menu.add_command(label="关闭", command=self._quit)
        self._rebuild_client_menu()
        self._sync_menu_labels()

    def _rebuild_client_menu(self) -> None:
        """切换客户端：列出本机已保存凭据，点选具体客户端/账户。"""
        if not hasattr(self, "_client_menu"):
            return
        self._client_menu.delete(0, "end")
        accounts = list_saved_accounts()
        if not accounts:
            for pid in PROVIDER_ORDER:
                mark = "✓ " if pid == self._active else "    "
                self._client_menu.add_command(
                    label=f"{mark}{DISPLAY.get(pid, pid)}",
                    command=lambda p=pid: self._set_active(p),
                )
            return
        for acc in accounts:
            mark = "✓ " if acc.account_id == self._account_id else "    "
            self._client_menu.add_command(
                label=f"{mark}{acc.label}",
                command=lambda a=acc.account_id: self._set_account(a),
            )

    def _sync_menu_labels(self) -> None:
        """开关/颜色变更后立刻刷新菜单文案。"""
        if not hasattr(self, "_menu"):
            return
        theme_name = THEME_LABELS.get(self._theme_id, self._theme_id)
        # 0刷新 1切换客户端 2分隔 3颜色 4分隔 5跟随 6置顶 7分隔 8关闭
        self._menu.entryconfig(3, label=f"颜色（当前：{theme_name}）")
        self._menu.entryconfig(5, label="跟随前台：开" if self._follow else "跟随前台：关")
        pinned = bool(self.root.attributes("-topmost"))
        self._menu.entryconfig(6, label="置顶：开" if pinned else "置顶：关")
        self._rebuild_client_menu()

    def _reopen_menu(self) -> None:
        """点完开关后立刻再弹出，直接看到开/关。"""
        x, y = self._menu_xy

        def _show() -> None:
            self._sync_menu_labels()
            try:
                self._menu.tk_popup(x, y)
            finally:
                self._menu.grab_release()

        self.root.after(1, _show)

    def _paint(self) -> None:
        frame = compose_widget(
            self._theme,
            used=self._used,
            ok=self._ok,
            name=self._name,
            reset=self._reset,
            pressure=self._pressure,
        )
        self._frame_w, self._frame_h = frame.size
        x = self.root.winfo_x()
        y = self.root.winfo_y()
        # 避免 Configure 递归：仅尺寸变化时改 geometry
        if self.root.winfo_width() != self._frame_w or self.root.winfo_height() != self._frame_h:
            self.root.geometry(f"{self._frame_w}x{self._frame_h}+{x}+{y}")
        if not self._hwnd:
            self.root.update_idletasks()
            self._hwnd = _hwnd(self.root)
            _enable_layered(self._hwnd)
            _hide_window_frame(self._hwnd)
        _push_layered(self._hwnd, frame, x, y)

    def _place_window(self) -> None:
        ui = self.config["ui"]
        w, h = self._frame_w, self._frame_h
        x, y = ui.get("window_x"), ui.get("window_y")
        if not isinstance(x, int) or not isinstance(y, int):
            sw = self.root.winfo_screenwidth()
            x = max(12, sw - w - 24)
            y = 48
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _on_press(self, event: tk.Event) -> None:
        self._dragging = False
        self._press_xy = (event.x_root, event.y_root)
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event: tk.Event) -> None:
        if abs(event.x_root - self._press_xy[0]) > 4 or abs(event.y_root - self._press_xy[1]) > 4:
            self._dragging = True
            x = event.x_root - self._drag_x
            y = event.y_root - self._drag_y
            self.root.geometry(f"+{x}+{y}")
            self._paint()

    def _on_release(self, _event: tk.Event) -> None:
        if self._dragging:
            self.config["ui"]["window_x"] = self.root.winfo_x()
            self.config["ui"]["window_y"] = self.root.winfo_y()
            save_config(self.config)
            return
        self._cycle()

    def _popup(self, event: tk.Event) -> None:
        self._menu_xy = (event.x_root, event.y_root)
        try:
            self._sync_menu_labels()
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _set_theme(self, theme_id: str) -> None:
        if theme_id not in THEMES:
            return
        self._theme_id = theme_id
        self._theme = THEMES[theme_id]
        self.config["ui"]["theme"] = theme_id
        save_config(self.config)
        self._paint()
        self._sync_menu_labels()
        self._reopen_menu()

    def _default_account_for(self, provider_id: str) -> str:
        accounts = [a for a in list_saved_accounts() if a.provider_id == provider_id]
        if not accounts:
            return provider_id
        for a in accounts:
            if a.is_active:
                return a.account_id
        return accounts[0].account_id

    def _cycle(self) -> None:
        # 左键仍按客户端轮换，不用邮箱当标题
        idx = PROVIDER_ORDER.index(self._active)
        self._set_active(PROVIDER_ORDER[(idx + 1) % len(PROVIDER_ORDER)])

    def _set_account(self, account_id: str) -> None:
        pid, _ = parse_account_id(account_id)
        if pid not in PROVIDER_ORDER:
            return
        if account_id == self._account_id and pid == self._active:
            self.refresh(force=True)
            return
        self._account_id = account_id
        self._active = pid
        self.config["ui"]["last_provider"] = pid
        self.config["ui"]["last_account_id"] = account_id
        save_config(self.config)
        # 切换时立刻清缓存，强制拉最新，避免重置后仍显示旧额度
        self._cached.pop(account_id, None)
        self._name = DISPLAY.get(pid, PROVIDER_LABELS.get(pid, pid))
        self._reset = "读取中…"
        self._paint()
        self.refresh(force=True)

    def _set_active(self, provider_id: str) -> None:
        if provider_id not in PROVIDER_ORDER:
            return
        account_id = self._default_account_for(provider_id)
        if provider_id == self._active and account_id == self._account_id:
            self.refresh(force=True)
            return
        self._set_account(account_id)

    def _toggle_follow(self) -> None:
        self._follow = not self._follow
        self.config["ui"]["follow_foreground"] = self._follow
        save_config(self.config)
        self._sync_menu_labels()
        self._reopen_menu()

    def _toggle_pin(self) -> None:
        top = not bool(self.root.attributes("-topmost"))
        self.root.attributes("-topmost", top)
        self.config["ui"]["always_on_top"] = top
        save_config(self.config)
        self._sync_menu_labels()
        self._reopen_menu()

    def _poll_focus(self) -> None:
        if self._follow:
            try:
                detected = detect_active_provider()
                if detected and detected != self._active:
                    self._set_active(detected)
            except Exception:
                pass
        self._focus_job = self.root.after(1200, self._poll_focus)

    def refresh(self, force: bool = False) -> None:
        # force 时允许打断排队感：仍跑新请求，用序号丢弃过期回调
        if self._is_refreshing and not force:
            return
        self._is_refreshing = True
        if force:
            self._cached.pop(self._account_id, None)
        pid = self._active
        account_id = self._account_id
        self._refresh_seq += 1
        seq = self._refresh_seq

        def worker() -> None:
            try:
                result = fetch_one(pid, account_id=account_id)
            except Exception as e:
                result = ProviderResult(
                    provider_id=pid,
                    name=DISPLAY.get(pid, pid),
                    ok=False,
                    status="error",
                    summary=str(e)[:80],
                    error=str(e),
                )
            self.root.after(0, lambda: self._on_done(account_id, result, seq))

        threading.Thread(target=worker, daemon=True).start()

    def _on_done(self, account_id: str, result: ProviderResult, seq: int) -> None:
        if seq != self._refresh_seq:
            return
        self._is_refreshing = False
        self._cached[account_id] = result
        if account_id == self._account_id:
            self._apply(result)
        # Antigravity 配额变化快，默认 60 秒；其它 120 秒
        default_iv = 60 if self._active == "antigravity" else 120
        interval = int(self.config["ui"].get("refresh_interval_sec", default_iv))
        if self._active == "antigravity":
            interval = min(interval, 60)
        if self._refresh_job:
            self.root.after_cancel(self._refresh_job)
        self._refresh_job = self.root.after(interval * 1000, lambda: self.refresh(force=True))

    def _apply(self, result: ProviderResult) -> None:
        # 悬浮窗只显示客户端名，不显示用户名
        self._name = DISPLAY.get(result.provider_id, result.name or result.provider_id)
        self._reset = _short_reset(result.reset_text) if result.ok else "读取失败"
        if result.ok:
            ring = result.ring_percent if result.ring_percent is not None else result.used_percent
            self._used = float(ring)
            self._pressure = float(result.used_percent)
        else:
            self._used = 0.0
            self._pressure = 0.0
        self._ok = result.ok
        self._paint()

    def _quit(self) -> None:
        self.config["ui"]["window_x"] = self.root.winfo_x()
        self.config["ui"]["window_y"] = self.root.winfo_y()
        self.config["ui"]["last_provider"] = self._active
        self.config["ui"]["last_account_id"] = self._account_id
        self.config["ui"]["follow_foreground"] = self._follow
        self.config["ui"]["opacity"] = 1.0
        self.config["ui"]["always_on_top"] = bool(self.root.attributes("-topmost"))
        self.config["ui"].pop("brightness", None)
        self.config["ui"]["theme"] = self._theme_id
        save_config(self.config)
        if self._focus_job:
            self.root.after_cancel(self._focus_job)
        if self._refresh_job:
            self.root.after_cancel(self._refresh_job)
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    AIUsageDeskApp().run()
