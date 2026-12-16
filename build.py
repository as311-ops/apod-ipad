#!/usr/bin/env python3
"""Baut aus dem aktuellen Astronomy Picture of the Day ein iPad-Hintergrundbild mit Beschreibung."""
import datetime
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Dict, List

from PIL import Image, ImageDraw, ImageFont

FEED_URL = "https://science.nasa.gov/feed/apod-basic/"
NS = {"apod": "https://science.nasa.gov/apod/"}
UA = "apod-ipad/1.0"
SIZE = 2732          # längste Kante großer iPads; quadratisch, damit hoch und quer passen
SAFE = 0.70          # Anteil der Kante, der in beiden Ausrichtungen sichtbar bleibt
SCALE = 2            # Pixel je Punkt
MAX_EXPLANATION = 420
FONT_DIR = os.environ.get("FONT_DIR", "/usr/share/fonts/truetype/dejavu")
FONT_BOLD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
FONT_REGULAR = os.path.join(FONT_DIR, "DejaVuSans.ttf")

Image.MAX_IMAGE_PIXELS = 400_000_000


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def plain(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def short_explanation(text: str) -> str:
    text = re.sub(r"^Explanation:\s*", "", plain(text))
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'(])", text)
    out = ""
    for s in sentences:
        if out and len(out) + len(s) + 1 > MAX_EXPLANATION:
            break
        out = f"{out} {s}".strip()
        if len(out) >= MAX_EXPLANATION * 0.6:
            break
    if len(out) > MAX_EXPLANATION:
        out = out[:MAX_EXPLANATION].rsplit(" ", 1)[0] + " …"
    return out


def latest_item() -> Dict[str, str]:
    root = ET.fromstring(fetch(FEED_URL))
    item = root.find("channel/item")
    if item is None:
        raise RuntimeError("Feed enthält keinen Eintrag")
    pub = item.findtext("pubDate") or ""
    data = {
        "title": plain(item.findtext("title") or ""),
        "hdurl": (item.findtext("apod:hdurl", namespaces=NS) or "").strip(),
        "page": (item.findtext("link") or "").strip(),
        "day": parsedate_to_datetime(pub).date().isoformat() if pub else datetime.date.today().isoformat(),
        "explanation": short_explanation(item.findtext("apod:explanation", namespaces=NS) or ""),
        "credit": plain(item.findtext("apod:credit", namespaces=NS) or ""),
    }
    if not data["hdurl"]:
        raise RuntimeError(f"Kein Bild im Eintrag „{data['title']}“")
    return data


def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> List[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and draw.textlength(trial, font=font) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def compose(src: Image.Image, item: Dict[str, str]) -> Image.Image:
    img = src.convert("RGB")
    ratio = min(SIZE / img.width, SIZE / img.height)
    img = img.resize((max(1, round(img.width * ratio)), max(1, round(img.height * ratio))), Image.LANCZOS)
    canvas = Image.new("RGB", (SIZE, SIZE), "black")
    canvas.paste(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2))

    u = SCALE
    safe = int(SIZE * SAFE)
    s0 = (SIZE - safe) // 2
    f_title = ImageFont.truetype(FONT_BOLD, int(28 * u))
    f_text = ImageFont.truetype(FONT_REGULAR, int(18 * u))
    f_meta = ImageFont.truetype(FONT_REGULAR, int(14 * u))
    pad, gap = int(18 * u), int(8 * u)
    margin = int(24 * u)
    box_w = safe - 2 * margin
    text_w = box_w - 2 * pad

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    blocks = [(wrap(d, item["title"], f_title, text_w), f_title, (255, 255, 255, 255), 1.2)]
    if item["explanation"]:
        blocks.append((wrap(d, item["explanation"], f_text, text_w), f_text, (230, 230, 230, 255), 1.4))
    meta = f"Astronomy Picture of the Day, {item['day']}"
    if item["credit"]:
        meta += f" · {item['credit']}"
    blocks.append((wrap(d, meta, f_meta, text_w), f_meta, (180, 180, 180, 255), 1.35))

    heights = [len(lines) * int(font.size * lh) for lines, font, _, lh in blocks]
    box_h = 2 * pad + sum(heights) + gap * (len(blocks) - 1)
    x0 = s0 + margin
    y1 = s0 + safe - int(110 * u)   # Abstand für das Dock
    y0 = y1 - box_h
    d.rounded_rectangle((x0, y0, x0 + box_w, y1), radius=int(12 * u), fill=(0, 0, 0, 150))
    y = y0 + pad
    for lines, font, color, lh in blocks:
        for line in lines:
            d.text((x0 + pad, y), line, font=font, fill=color)
            y += int(font.size * lh)
        y += gap
    return Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")


def main(out_dir: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    item = latest_item()
    data = fetch(item["hdurl"])
    if len(data) < 10_000:
        raise RuntimeError(f"Download zu klein ({len(data)} Bytes): {item['hdurl']}")
    tmp = os.path.join(out_dir, "_original")
    with open(tmp, "wb") as fh:
        fh.write(data)
    with Image.open(tmp) as src:
        src.draft("RGB", (SIZE, SIZE))
        compose(src, item).save(os.path.join(out_dir, "apod.jpg"), "JPEG", quality=88)
    os.remove(tmp)
    with open(os.path.join(out_dir, "apod.json"), "w", encoding="utf-8") as fh:
        json.dump(item, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(
            "<!DOCTYPE html><meta charset='utf-8'><meta name='robots' content='noindex'>"
            f"<title>APOD {html.escape(item['day'])}</title>"
            "<body style='margin:0;background:#000'>"
            "<img src='apod.jpg' style='width:100%;height:auto;display:block' alt=''>"
        )
    print(f"{item['day']} {item['title']} -> {out_dir}/apod.jpg")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "site"))
