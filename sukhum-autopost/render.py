"""Генератор поста и Reels «Погода в Сухуме + новость дня».
render_post(data, path) -> JPEG 1080x1350
render_reel(data, path, ffmpeg='ffmpeg') -> MP4 1080x1920, 10 c
"""
import math, random, subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter

import os
FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "Montserrat.ttf")

MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

# WMO weather codes -> (текст, тип)
WMO = {
    0: ("Ясно", "clear"), 1: ("Преимущественно ясно", "clear"),
    2: ("Переменная облачность", "partly"), 3: ("Пасмурно", "cloudy"),
    45: ("Туман", "fog"), 48: ("Туман с изморозью", "fog"),
    51: ("Слабая морось", "rain"), 53: ("Морось", "rain"), 55: ("Сильная морось", "rain"),
    56: ("Ледяная морось", "rain"), 57: ("Ледяная морось", "rain"),
    61: ("Небольшой дождь", "rain"), 63: ("Дождь", "rain"), 65: ("Сильный дождь", "rain"),
    66: ("Ледяной дождь", "rain"), 67: ("Ледяной дождь", "rain"),
    71: ("Небольшой снег", "snow"), 73: ("Снег", "snow"), 75: ("Сильный снег", "snow"),
    77: ("Снежная крупа", "snow"),
    80: ("Ливень", "rain"), 81: ("Ливень", "rain"), 82: ("Сильный ливень", "rain"),
    85: ("Снегопад", "snow"), 86: ("Сильный снегопад", "snow"),
    95: ("Гроза", "storm"), 96: ("Гроза с градом", "storm"), 99: ("Гроза с градом", "storm"),
}

PALETTE = {  # верх, низ, акцент
    "clear":  ((22, 94, 160), (222, 146, 74), (255, 196, 70)),
    "partly": ((36, 82, 122), (138, 176, 202), (255, 200, 90)),
    "cloudy": ((52, 64, 76), (124, 138, 150), (120, 190, 230)),
    "fog":    ((84, 96, 106), (168, 176, 182), (120, 190, 230)),
    "rain":   ((22, 36, 54), (70, 104, 138), (90, 190, 255)),
    "snow":   ((62, 98, 150), (206, 220, 236), (120, 200, 255)),
    "storm":  ((14, 20, 36), (52, 70, 94), (255, 214, 64)),
}


def font(size, weight="Bold"):
    f = ImageFont.truetype(FONT_PATH, size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def describe(code):
    return WMO.get(int(code), ("—", "cloudy"))


def fmt_temp(t):
    t = round(t)
    return f"+{t}°" if t > 0 else f"{t}°"


def date_line(d):
    return f"{d.day} {MONTHS[d.month - 1]} · {WEEKDAYS[d.weekday()]}"


def gradient(w, h, top, bottom):
    base = Image.new("RGB", (1, h))
    for y in range(h):
        k = y / (h - 1)
        base.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    return base.resize((w, h))


def wrap(draw, text, fnt, max_w, max_lines):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        test = (cur + " " + w_).strip()
        if draw.textlength(test, font=fnt) <= max_w:
            cur = test
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while draw.textlength(lines[-1] + "…", font=fnt) > max_w:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] += "…"
    return lines


# ---------- иконка погоды ----------
def draw_icon(img, kind, cx, cy, s, accent, phase=0.0):
    """Рисует иконку размером ~s на RGBA-слое. phase 0..1 для анимации."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sun_c = (255, 206, 84, 255)
    cloud_c = (240, 244, 248, 245) if kind not in ("storm", "rain") else (200, 210, 222, 245)

    def sun(x, y, r):
        rot = phase * math.pi / 4
        for i in range(8):
            a = rot + i * math.pi / 4
            d.line([(x + math.cos(a) * r * 1.35, y + math.sin(a) * r * 1.35),
                    (x + math.cos(a) * r * 1.75, y + math.sin(a) * r * 1.75)],
                   fill=sun_c, width=max(4, int(r * 0.16)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=sun_c)

    def cloud(x, y, w):
        h = w * 0.42
        d.rounded_rectangle([x - w / 2, y, x + w / 2, y + h], radius=h / 2, fill=cloud_c)
        d.ellipse([x - w * 0.32, y - h * 0.55, x + w * 0.05, y + h * 0.75], fill=cloud_c)
        d.ellipse([x - w * 0.1, y - h * 0.95, x + w * 0.34, y + h * 0.7], fill=cloud_c)

    if kind == "clear":
        sun(cx, cy, s * 0.32)
    elif kind == "partly":
        sun(cx + s * 0.18, cy - s * 0.12, s * 0.24)
        cloud(cx - s * 0.05, cy + s * 0.02, s * 0.8)
    else:
        cloud(cx, cy - s * 0.12, s * 0.9)
        base_y = cy + s * 0.32
        if kind == "rain":
            for i in range(4):
                x = cx - s * 0.3 + i * s * 0.2
                off = ((phase * 3 + i * 0.37) % 1) * s * 0.12
                d.line([(x, base_y + off), (x - s * 0.05, base_y + off + s * 0.16)],
                       fill=(120, 200, 255, 255), width=max(4, int(s * 0.035)))
        elif kind == "snow":
            for i in range(4):
                x = cx - s * 0.3 + i * s * 0.2
                y = base_y + ((phase * 2 + i * 0.29) % 1) * s * 0.14
                r = s * 0.035
                d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 255))
        elif kind == "storm":
            x, y = cx, base_y - s * 0.02
            d.polygon([(x + s * 0.05, y), (x - s * 0.12, y + s * 0.22), (x, y + s * 0.22),
                       (x - s * 0.07, y + s * 0.42), (x + s * 0.16, y + s * 0.14),
                       (x + s * 0.03, y + s * 0.14), (x + s * 0.1, y)], fill=accent + (255,))
        elif kind == "fog":
            for i in range(3):
                y = base_y + i * s * 0.08
                d.rounded_rectangle([cx - s * 0.4, y, cx + s * 0.4, y + s * 0.035],
                                    radius=6, fill=(235, 240, 244, 220))
    img.alpha_composite(layer)


# ---------- общие блоки ----------
def stat_items(data):
    return [
        ("Мин / макс", f"{fmt_temp(data['tmin'])} / {fmt_temp(data['tmax'])}"),
        ("Ветер", f"{data['wind_kmh'] / 3.6:.0f} м/с"),
        ("Влажность", f"{data['humidity']:.0f}%"),
        ("Восход / закат", f"{data['sunrise']} / {data['sunset']}"),
    ]


def draw_stats(img, x0, y0, w, h, data, alpha=1.0):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    items = stat_items(data)
    gap = 18
    bw = (w - gap) / 2
    bh = (h - gap) / 2
    fl, fv = font(26, "Medium"), font(40, "Bold")
    for i, (label, val) in enumerate(items):
        bx = x0 + (i % 2) * (bw + gap)
        by = y0 + (i // 2) * (bh + gap)
        d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=28,
                            fill=(255, 255, 255, int(40 * alpha)),
                            outline=(255, 255, 255, int(70 * alpha)), width=2)
        d.text((bx + 30, by + 18), label.upper(), font=fl, fill=(255, 255, 255, int(190 * alpha)))
        d.text((bx + 30, by + bh - 20), val, font=fv, fill=(255, 255, 255, int(255 * alpha)), anchor="ls")
    img.alpha_composite(layer)


def news_height(w, data, max_lines=5, size=38):
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    n = len(wrap(d, data["news_text"], font(size, "SemiBold"), w - 88, max_lines))
    return 44 + 34 + 24 + int(size * 1.32) * n + 22 + 30 + 44


def draw_news(img, x0, y0, w, data, accent, alpha=1.0, max_lines=5, size=38):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pad = 44
    fl, ft, fs = font(26, "Bold"), font(size, "SemiBold"), font(24, "Medium")
    lines = wrap(d, data["news_text"], ft, w - pad * 2, max_lines)
    lh = int(size * 1.32)
    h = pad + 34 + 24 + lh * len(lines) + 22 + 30 + pad
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x0, y0 + 14, x0 + w, y0 + h + 14], radius=36,
                                             fill=(0, 0, 0, int(70 * alpha)))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=36, fill=(255, 255, 255, int(240 * alpha)))
    dot_r = 8
    d.ellipse([x0 + pad, y0 + pad + 9, x0 + pad + dot_r * 2, y0 + pad + 9 + dot_r * 2],
              fill=(220, 60, 60, int(255 * alpha)))
    d.text((x0 + pad + 28, y0 + pad), "НОВОСТЬ ДНЯ", font=fl, fill=(30, 40, 52, int(255 * alpha)))
    y = y0 + pad + 34 + 24
    for ln in lines:
        d.text((x0 + pad, y), ln, font=ft, fill=(20, 26, 34, int(255 * alpha)))
        y += lh
    d.text((x0 + pad, y + 22), "Источник: " + data["news_source"], font=fs,
           fill=(110, 120, 132, int(255 * alpha)))
    img.alpha_composite(layer)
    return h


def header(img, data, x, y, alpha=1.0):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text((x, y), "СУХУМ", font=font(64, "ExtraBold"), fill=(255, 255, 255, int(255 * alpha)))
    d.text((x, y + 84), "Погода · " + date_line(data["date"]), font=font(32, "Medium"),
           fill=(255, 255, 255, int(205 * alpha)))
    img.alpha_composite(layer)


def footer(img, data, y, alpha=1.0):
    if not data.get("handle"):
        return
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text((img.width / 2, y), data["handle"], font=font(28, "SemiBold"),
           fill=(255, 255, 255, int(200 * alpha)), anchor="mm")
    img.alpha_composite(layer)


# ---------- ПОСТ ----------
def render_post(data, path):
    W, H, M = 1080, 1350, 72
    cond, kind = describe(data["code"])
    top, bot, accent = PALETTE[kind]
    img = gradient(W, H, top, bot).convert("RGBA")

    header(img, data, M, M - 6)
    draw_icon(img, kind, W - M - 150, 330, 300, accent)

    d = ImageDraw.Draw(img)
    d.text((M - 8, 200), fmt_temp(data["temp"]), font=font(230, "Bold"), fill="white")
    d.text((M, 470), cond, font=font(46, "Bold"), fill="white")
    d.text((M, 530), f"ощущается как {fmt_temp(data['feels'])}", font=font(32, "Medium"),
           fill=(255, 255, 255, 210))

    draw_stats(img, M, 600, W - 2 * M, 260, data)
    nh = news_height(W - 2 * M, data, 4, 36)
    draw_news(img, M, H - 88 - nh, W - 2 * M, data, accent, max_lines=4, size=36)
    footer(img, data, H - 42)
    img.convert("RGB").save(path, "JPEG", quality=92)
    return path


# ---------- REELS ----------
def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def render_reel(data, path, ffmpeg="ffmpeg", seconds=10, fps=30):
    W, H, M = 1080, 1920, 80
    cond, kind = describe(data["code"])
    top, bot, accent = PALETTE[kind]
    bg = gradient(W, H, top, bot).convert("RGBA")
    rnd = random.Random(7)
    parts = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(0.6, 1.4)) for _ in range(110)]
    N = seconds * fps
    audio_path = path + ".wav"
    make_ambient(kind, audio_path, seconds)
    proc = subprocess.Popen(
        [ffmpeg, "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
         "-i", audio_path,
         "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", "-x264-params", "rc-lookahead=0:sync-lookahead=0", "-crf", "20",
         "-pix_fmt", "yuv420p", "-profile:v", "high", "-movflags", "+faststart",
         "-c:a", "aac", "-b:a", "128k", path],
        stdin=subprocess.PIPE)

    target = round(data["temp"])
    for f in range(N):
        t = f / fps
        img = bg.copy()
        # частицы: дождь / снег / пыль-блики
        pl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pd = ImageDraw.Draw(pl)
        for (x, y, s) in parts:
            if kind in ("rain", "storm"):
                yy = (y + t * 1400 * s) % H
                xx = (x - t * 160 * s) % W
                pd.line([(xx, yy), (xx - 8 * s, yy + 46 * s)], fill=(180, 220, 255, 90), width=3)
            elif kind == "snow":
                yy = (y + t * 160 * s) % H
                xx = (x + math.sin(t * 2 + y) * 30) % W
                r = 4 * s
                pd.ellipse([xx - r, yy - r, xx + r, yy + r], fill=(255, 255, 255, 170))
            else:
                yy = (y - t * 40 * s) % H
                r = 3 * s
                pd.ellipse([x - r, yy - r, x + r, yy + r], fill=(255, 255, 255, 45))
        img.alpha_composite(pl)
        if kind == "storm" and int(t * 10) in (32, 33, 71):
            img.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, 70)))

        a1 = ease(t / 0.8)
        header(img, data, M, int(150 - 40 * (1 - a1)), a1)
        a2 = ease((t - 0.5) / 0.8)
        if a2 > 0:
            draw_icon(img, kind, W - M - 170, 520, int(340 * (0.7 + 0.3 * a2)), accent, phase=t / 2)
            cur = round(target * ease((t - 0.5) / 1.3))
            d = ImageDraw.Draw(img)
            d.text((M - 8, 380), fmt_temp(cur) if cur != 0 or target == 0 else "0°",
                   font=font(260, "Bold"), fill=(255, 255, 255, int(255 * a2)))
            d.text((M, 690), cond, font=font(54, "Bold"), fill=(255, 255, 255, int(255 * a2)))
            d.text((M, 760), f"ощущается как {fmt_temp(data['feels'])}", font=font(36, "Medium"),
                   fill=(255, 255, 255, int(210 * a2)))
        a3 = ease((t - 1.6) / 0.8)
        if a3 > 0:
            draw_stats(img, M, int(850 + 60 * (1 - a3)), W - 2 * M, 330, data, a3)
        a4 = ease((t - 3.2) / 0.9)
        if a4 > 0:
            draw_news(img, M, int(1240 + 300 * (1 - a4)), W - 2 * M, data, accent, a4,
                      max_lines=6, size=40)
        footer(img, data, H - 110, ease((t - 4) / 1))
        if t > seconds - 0.5:  # затемнение в конце для бесшовного повтора
            k = (t - (seconds - 0.5)) / 0.5
            img.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(120 * k))))
        proc.stdin.write(img.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()
    return path


def make_ambient(kind, path, seconds=10, sr=44100, seed=3):
    """Синтезирует фоновый звук под погоду (без чужих треков). WAV stereo 16-bit."""
    import numpy as np, wave
    rng = np.random.default_rng(seed)
    n = seconds * sr
    t = np.arange(n) / sr

    def onepole(x, a):
        y = np.empty_like(x); acc = 0.0
        for i in range(len(x)):
            acc += a * (x[i] - acc); y[i] = acc
        return y

    def lp(x, a):  # быстрый one-pole через scipy, если есть
        try:
            from scipy.signal import lfilter
            return lfilter([a], [1, a - 1], x)
        except Exception:
            return onepole(x, a)

    chords = {"clear": [261.63, 329.63, 392.0, 587.33], "partly": [261.63, 329.63, 392.0, 493.88],
              "cloudy": [220.0, 261.63, 329.63, 392.0], "fog": [220.0, 261.63, 329.63, 440.0],
              "rain": [220.0, 261.63, 329.63, 493.88], "snow": [293.66, 369.99, 440.0, 659.25],
              "storm": [196.0, 233.08, 293.66, 349.23]}
    out = np.zeros((n, 2))
    # пэд
    for k, f in enumerate(chords.get(kind, chords["cloudy"])):
        for det, ch in ((-0.6, 0), (0.6, 1)):
            ph = rng.uniform(0, 6.28)
            trem = 0.75 + 0.25 * np.sin(2 * np.pi * (0.13 + 0.05 * k) * t + ph)
            out[:, ch] += np.sin(2 * np.pi * (f + det) * t + ph) * trem * 0.05
            out[:, ch] += np.sin(2 * np.pi * (f / 2 + det) * t) * 0.025
    # мягкие «капли-колокольчики» для ясной/снежной погоды
    if kind in ("clear", "partly", "snow"):
        scale = [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5]
        pos = 0.6
        while pos < seconds - 1:
            f = scale[rng.integers(len(scale))]
            i0 = int(pos * sr); L = int(1.6 * sr); L = min(L, n - i0)
            tt = np.arange(L) / sr
            env = np.exp(-tt * 3.2)
            s = (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(2 * np.pi * 2 * f * tt)) * env * 0.07
            pan = rng.uniform(0.3, 0.7)
            out[i0:i0 + L, 0] += s * (1 - pan); out[i0:i0 + L, 1] += s * pan
            pos += rng.choice([0.5, 0.75, 1.0])
    # дождь
    if kind in ("rain", "storm"):
        for ch in (0, 1):
            wn = rng.standard_normal(n)
            hiss = wn - lp(wn, 0.2)
            body = lp(rng.standard_normal(n), 0.08)
            out[:, ch] += hiss * 0.05 + body * 0.18
        for _ in range(int(seconds * 25)):  # отдельные капли
            i0 = rng.integers(0, n - 2000); L = 600
            tt = np.arange(L) / sr
            s = np.sin(2 * np.pi * rng.uniform(1800, 4200) * tt) * np.exp(-tt * 90) * rng.uniform(0.02, 0.06)
            ch = rng.integers(2); out[i0:i0 + L, ch] += s
    # ветер
    if kind in ("cloudy", "fog", "storm"):
        mod = 0.5 + 0.5 * np.sin(2 * np.pi * 0.11 * t) * np.sin(2 * np.pi * 0.07 * t + 1)
        for ch in (0, 1):
            w_ = lp(rng.standard_normal(n), 0.03)
            out[:, ch] += w_ * mod * 0.35
    # гром, синхронно со вспышкой на 3.2 c
    if kind == "storm":
        i0 = int(3.25 * sr); L = n - i0
        tt = np.arange(L) / sr
        r = lp(lp(rng.standard_normal(L), 0.01), 0.02)
        r = r / (np.abs(r).max() + 1e-9) * np.exp(-tt * 0.9) * (1 - np.exp(-tt * 30)) * 0.8
        out[i0:, 0] += r; out[i0:, 1] += r * 0.9
    # огибающая
    fade = int(0.8 * sr)
    env = np.ones(n); env[:fade] = np.linspace(0, 1, fade); env[-fade:] = np.linspace(1, 0, fade)
    out *= env[:, None]
    out = out / (np.abs(out).max() + 1e-9) * 0.7
    pcm = (out * 32767).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(pcm.tobytes())
    return path
