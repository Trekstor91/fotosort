"""Symbole: Segoe Fluent Icons (Windows 11) bzw. Segoe MDL2 Assets (Windows 10).

Wo keine dieser Schriften installiert ist (macOS, Linux), zeichnet die App eigene 1-px-Strichsymbole
im 16-px-Raster nach. Die Zeichen-Codes entsprechen der Segoe-Fluent-Icons-Tabelle von Microsoft
(learn.microsoft.com/windows/apps/design/style/segoe-fluent-icons-font) – auf Windows gegenprüfen.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

GLYPHS = {
    "folder": "", "open_folder": "", "preview": "", "photo": "",
    "similar": "", "report": "", "settings": "", "play": "", "pause": "",
    "cancel": "", "check": "", "info": "", "warning": "", "error": "",
    "success": "", "filter": "", "zoom": "", "undo": "", "export": "",
    "camera": "", "video": "", "history": "", "calendar": "", "skip": "",
    "screenshot": "", "tune": "", "back": "", "next": "",
}

# Eigene Strichsymbole (16er-Raster, 1 px Strich, keine Füllung).
_P = 'fill="none" stroke="#000" stroke-width="1" stroke-linecap="round" stroke-linejoin="round"'
SVG = {
    "folder": f'<path {_P} d="M1.5 4.5v8a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1v-6a1 1 0 0 0-1-1H8L6.5 3.5h-4a1 1 0 0 0-1 1z"/>',
    "open_folder": f'<path {_P} d="M1.5 12.5v-8a1 1 0 0 1 1-1h4L8 5h4.5a1 1 0 0 1 1 1v1.5M1.5 12.5l2-5h11l-2 6h-10a1 1 0 0 1-1-1z"/>',
    "preview": f'<path {_P} d="M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8z"/><circle {_P} cx="8" cy="8" r="2.5"/>',
    "photo": f'<rect {_P} x="1.5" y="2.5" width="13" height="11" rx="1"/><path {_P} d="M1.5 11l3.5-3.5 3 3 2-2 4.5 4"/><circle {_P} cx="11" cy="5.5" r="1"/>',
    "similar": f'<rect {_P} x="4.5" y="4.5" width="10" height="9" rx="1"/><path {_P} d="M2.5 11.5h-0a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1"/>',
    "report": f'<path {_P} d="M3.5 1.5h6l3 3v10h-9z"/><path {_P} d="M9.5 1.5v3h3M5.5 8h5M5.5 10.5h5M5.5 13h3"/>',
    "settings": f'<circle {_P} cx="8" cy="8" r="2"/><path {_P} d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/>',
    "play": f'<path {_P} d="M4.5 2.5v11l9-5.5z"/>',
    "pause": f'<path {_P} d="M5 2.5v11M11 2.5v11"/>',
    "cancel": f'<path {_P} d="M3.5 3.5l9 9M12.5 3.5l-9 9"/>',
    "check": f'<path {_P} d="M2.5 8.5l3.5 3.5 7.5-8"/>',
    "info": f'<circle {_P} cx="8" cy="8" r="6.5"/><path {_P} d="M8 7v4.5M8 4.6v.1"/>',
    "warning": f'<path {_P} d="M8 1.8l6.5 11.7h-13z"/><path {_P} d="M8 6v3.5M8 11.6v.1"/>',
    "error": f'<circle {_P} cx="8" cy="8" r="6.5"/><path {_P} d="M5.5 5.5l5 5M10.5 5.5l-5 5"/>',
    "success": f'<circle {_P} cx="8" cy="8" r="6.5"/><path {_P} d="M5 8.2l2 2 4-4.4"/>',
    "filter": f'<path {_P} d="M1.5 2.5h13l-5 6v5l-3-1.5v-3.5z"/>',
    "zoom": f'<circle {_P} cx="6.5" cy="6.5" r="4.5"/><path {_P} d="M10 10l4.5 4.5M4.5 6.5h4M6.5 4.5v4"/>',
    "undo": f'<path {_P} d="M4.5 6.5h6a3.5 3.5 0 0 1 0 7h-4M4.5 6.5l3-3M4.5 6.5l3 3"/>',
    "export": f'<path {_P} d="M8 10V1.5M5 4.5l3-3 3 3M3.5 7.5h-1v7h11v-7h-1"/>',
    "camera": f'<path {_P} d="M1.5 5.5a1 1 0 0 1 1-1h2l1.5-2h4l1.5 2h2a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1z"/><circle {_P} cx="8" cy="8.5" r="2.5"/>',
    "video": f'<rect {_P} x="1.5" y="3.5" width="9.5" height="9" rx="1"/><path {_P} d="M11 7l3.5-2v6L11 9"/>',
    "history": f'<circle {_P} cx="8" cy="8" r="6.5"/><path {_P} d="M8 4.5V8l2.5 1.5"/>',
    "calendar": f'<rect {_P} x="1.5" y="2.5" width="13" height="12" rx="1"/><path {_P} d="M1.5 6h13M5 1v3M11 1v3"/>',
    "skip": f'<path {_P} d="M3.5 3l6 5-6 5zM12.5 3v10"/>',
    "screenshot": f'<path {_P} d="M1.5 5V2.5a1 1 0 0 1 1-1H5M11 1.5h2.5a1 1 0 0 1 1 1V5M14.5 11v2.5a1 1 0 0 1-1 1H11M5 14.5H2.5a1 1 0 0 1-1-1V11"/>',
    "tune": f'<path {_P} d="M2 4h7M12 4h2M2 12h2M7 12h7"/><circle {_P} cx="10.5" cy="4" r="1.5"/><circle {_P} cx="5.5" cy="12" r="1.5"/>',
    "back": f'<path {_P} d="M14 8H2.5M7 3.5L2.5 8 7 12.5"/>',
    "next": f'<path {_P} d="M2 8h11.5M9 3.5L13.5 8 9 12.5"/>',
}


@lru_cache(maxsize=1)
def glyph_family() -> str:
    fams = set(QFontDatabase.families())
    for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
        if f in fams:
            return f
    return ""


def pixmap(name: str, color: str, size: int = 16, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fam = glyph_family()
    if fam and name in GLYPHS:
        f = QFont(fam)
        f.setPixelSize(size)
        p.setFont(f)
        p.setPen(_qcolor(color))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, GLYPHS[name])
    else:
        body = SVG.get(name, SVG["info"])
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="{size}" height="{size}">'
               f'{body}</svg>')
        # Strichstärke an Größe anpassen: 1 px bei 16 px
        svg = svg.replace('stroke="#000"', f'stroke="{_hex(color)}" stroke-opacity="{_alpha(color)}"')
        svg = svg.replace('stroke-width="1"', f'stroke-width="{16 / size:.3f}"')
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


def icon(name: str, color: str, size: int = 16) -> QIcon:
    return QIcon(pixmap(name, color, size))


def _qcolor(c: str) -> QColor:
    if c.startswith("rgba"):
        r, g, b, a = [float(x) for x in c[5:-1].split(",")]
        return QColor(int(r), int(g), int(b), int(a * 255))
    return QColor(c)


def _hex(c: str) -> str:
    return _qcolor(c).name()


def _alpha(c: str) -> str:
    return f"{_qcolor(c).alphaF():.3f}"


def checkmark_file(color: str) -> str:
    """Haken-Grafik für QCheckBox im Stylesheet (Datei im Benutzer-Cache)."""
    from ..config import user_config_dir
    d = user_config_dir() / "ui-cache"
    d.mkdir(parents=True, exist_ok=True)
    name = "check-" + hashlib.md5(color.encode()).hexdigest()[:8] + ".svg"
    p: Path = d / name
    if not p.exists():
        p.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
                     f'<path fill="none" stroke="{_hex(color)}" stroke-width="1.5" stroke-linecap="round" '
                     'stroke-linejoin="round" d="M3.5 8.5l3 3 6-6.5"/></svg>', encoding="utf-8")
    return p.as_posix()


