"""Сторис «Старый Сухум» 1080x1920: открытка как есть (без фильтров) в раме + погода + новость."""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
FD = os.path.join(HERE, "fonts")
FONTS = {
    "title": "PlayfairDisplay_900Black_Italic.ttf",
    "body": "Lora_500Medium.ttf",
    "bodyb": "Lora_700Bold.ttf",
    "italic": "Lora_400Regular_Italic.ttf",
}
_FC = {}


def F(role, size):
    k = (role, size)
    if k not in _FC:
        _FC[k] = ImageFont.truetype(os.path.join(FD, FONTS[role]), size)
    return _FC[k]


MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

# фон (верх, низ), акцент
THEME = {
    "clear":  ((122, 58, 36), (196, 120, 52), (246, 214, 150)),
    "partly": ((70, 72, 92), (176, 118, 70), (240, 214, 160)),
    "cloudy": ((54, 62, 70), (112, 112, 104), (228, 214, 180)),
    "fog":    ((86, 92, 96), (150, 146, 134), (236, 226, 200)),
    "rain":   ((26, 44, 62), (62, 92, 104), (226, 210, 170)),
    "snow":   ((70, 92, 120), (170, 184, 196), (250, 244, 226)),
    "storm":  ((20, 24, 38), (58, 56, 74), (236, 200, 120)),
}
CREAM = (246, 236, 214)


def fmt_temp(t):
    t = round(t)
    return f"+{t}°" if t > 0 else f"{t}°"


def _canvas_bg(w, h, top, bot, seed=2):
    """Фон: градиент + лёгкая фактура холста (только фон, не открытка)."""
    rng = np.random.default_rng(seed)
    k = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    g = np.array(top, np.float32) * (1 - k) + np.array(bot, np.float32) * k
    g = np.repeat(g, w, axis=1)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    tex = (np.sin(x * 1.9) + np.sin(y * 1.9)) * 0.25 + rng.standard_normal((h, w)).astype(np.float32) * 0.35
    g *= (1 + tex[..., None] * 0.05)
    return Image.fromarray(np.clip(g, 0, 255).astype(np.uint8))


def _wrap(d, text, fnt, max_w, max_lines):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if d.textlength(t, font=fnt) <= max_w:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while d.textlength(lines[-1] + "…", font=fnt) > max_w:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] += "…"
    return lines


def _ornament(d, cx, y, half, color):
    d.line([(cx - half, y), (cx - 22, y)], fill=color, width=2)
    d.line([(cx + 22, y), (cx + half, y)], fill=color, width=2)
    d.polygon([(cx, y - 10), (cx + 12, y), (cx, y + 10), (cx - 12, y)], fill=color)
    for s in (-1, 1):
        d.ellipse([cx + s * half - 4, y - 4, cx + s * half + 4, y + 4], fill=color)


def render_story(data, cond, kind, photo_path, photo_caption, out_path):
    W, H = 1080, 1920
    top, bot, accent = THEME.get(kind, THEME["cloudy"])
    img = _canvas_bg(W, H, top, bot).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.text((W / 2, 300), "Сухумъ", font=F("title", 150), fill=CREAM, anchor="ms")
    dt = data["date"]
    d.text((W / 2, 358), f"погода на {dt.day} {MONTHS[dt.month - 1]} · {WEEKDAYS[dt.weekday()]}",
           font=F("italic", 38), fill=CREAM + (225,), anchor="ms")

    # открытка как есть: без обрезки и фильтров, только масштаб под рамку
    photo = Image.open(photo_path).convert("RGB")
    bw, bh = 940, 660
    k = min(bw / photo.width, bh / photo.height)
    pw, ph = int(photo.width * k), int(photo.height * k)
    pic = photo.resize((pw, ph), Image.LANCZOS)
    px, py = (W - pw) // 2, 410 + (bh - ph) // 2
    fr = 16
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle([px - fr, py - fr + 18, px + pw + fr, py + ph + fr + 18], fill=(0, 0, 0, 150))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(20)))
    d = ImageDraw.Draw(img)
    d.rectangle([px - fr, py - fr, px + pw + fr, py + ph + fr], fill=(150, 112, 56))
    d.rectangle([px - fr + 4, py - fr + 4, px + pw + fr - 4, py + ph + fr - 4], fill=(201, 160, 88))
    d.rectangle([px - 5, py - 5, px + pw + 5, py + ph + 5], fill=(96, 68, 32))
    img.paste(pic, (px, py))
    d.text((W / 2, max(py + ph + fr + 50, 1120)), photo_caption, font=F("italic", 30), fill=CREAM + (215,), anchor="ms")

    # погода
    y0 = 1170
    tf = F("bodyb", 170)
    t = fmt_temp(data["temp"])
    tw = d.textlength(t, font=tf)
    d.text((max(70, 500 - tw), y0 + 168), t, font=tf, fill=accent, anchor="ls")
    x1 = 540
    d.text((x1, y0 + 30), cond, font=F("bodyb", 46), fill=CREAM)
    rows = [f"ощущается как {fmt_temp(data['feels'])}",
            f"днём {fmt_temp(data['tmin'])} … {fmt_temp(data['tmax'])}",
            f"ветер {data['wind_kmh'] / 3.6:.0f} м/с · влажность {data['humidity']:.0f}%"]
    for i, r in enumerate(rows):
        d.text((x1, y0 + 100 + i * 46), r, font=F("body", 31), fill=CREAM + (225,))

    # новость
    ny = 1470
    _ornament(d, W / 2, ny, 300, accent)
    d.text((W / 2, ny + 62), "НОВОСТЬ ДНЯ", font=F("bodyb", 26), fill=accent, anchor="ms")
    fnt = F("body", 34)
    lines = _wrap(d, data["news_text"], fnt, W - 180, 3)
    for i, ln in enumerate(lines):
        d.text((W / 2, ny + 112 + i * 46), ln, font=fnt, fill=CREAM, anchor="ms")
    yy = ny + 112 + len(lines) * 46 + 2
    d.text((W / 2, yy), "по материалам: " + data["news_source"], font=F("italic", 26), fill=CREAM + (180,), anchor="ms")
    if data.get("handle"):
        d.text((W / 2, 1775), data["handle"], font=F("bodyb", 30), fill=CREAM + (200,), anchor="ms")
    img.convert("RGB").save(out_path, "JPEG", quality=92)
    return out_path
