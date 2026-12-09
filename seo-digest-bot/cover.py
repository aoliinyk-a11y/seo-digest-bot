"""Обкладинка дайджесту за брендбуком Inweb 2026.

Фон — основний зелений #003B29, логотип — офіційний білий PNG без змін,
шрифт — Geist, акцент — лимонний #F0FC7E (дозволена комбінація
«зелений + лимонний», дрібний текст — світлий або лимонний на зеленому).
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent / "assets"
GREEN = "#003B29"
LEMON = "#F0FC7E"
LIGHT = "#F7F7F7"

W, H = 1280, 720
PAD = 96  # ліва вісь і поля


def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ROOT / "fonts" / f"Geist-{weight}.ttf"), size)


def make_cover(date_range: str, count: int) -> bytes:
    img = Image.new("RGB", (W, H), GREEN)
    d = ImageDraw.Draw(img)

    # Логотип: пропорційне масштабування, захисне поле більше 0.5x висоти
    logo = Image.open(ROOT / "logos" / "logo-inweb-white.png").convert("RGBA")
    lw = 300
    logo = logo.resize((lw, round(logo.height * lw / logo.width)), Image.LANCZOS)
    img.paste(logo, (PAD, PAD), logo)

    # Надзаголовок
    d.text((PAD, 300), "Щотижневий дайджест", font=_font("Medium", 34), fill=LEMON)
    # Головний заголовок — одна сильна думка
    d.text((PAD, 345), "SEO-новини тижня", font=_font("ExtraBold", 104), fill=LIGHT)
    # Цифри — факти тижня
    d.text((PAD, 480), f"{date_range}  ·  топ-{count}",
           font=_font("Regular", 40), fill=LIGHT)

    # Слоган внизу
    d.text((PAD, H - PAD - 28), "Керуємо цифрами. Відсікаємо зайве.",
           font=_font("Medium", 28), fill=LEMON)

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def make_banner(date_range: str, count: int) -> bytes:
    """Плашка над новинами: заголовок і дати зліва, лого Runner SEO справа."""
    bw, bh, pad = 1280, 360, 72
    img = Image.new("RGB", (bw, bh), GREEN)
    d = ImageDraw.Draw(img)
    d.text((pad, 72), "Щотижневий дайджест", font=_font("Medium", 34), fill=LEMON)
    d.text((pad, 120), "SEO-новини тижня", font=_font("ExtraBold", 80), fill=LIGHT)
    d.text((pad, 238), f"{date_range}  ·  топ-{count}",
           font=_font("Regular", 40), fill=LIGHT)

    logo_path = ROOT / "logos" / "runner-seo.png"
    if logo_path.exists():
        size = 260
        logo = Image.open(logo_path).convert("RGBA").resize((size, size), Image.LANCZOS)
        img.paste(logo, (bw - pad - size + 32, (bh - size) // 2), logo)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


if __name__ == "__main__":
    Path("banner-preview.png").write_bytes(make_banner("07.12 – 14.12.2026", 10))
    print("banner-preview.png")
