"""Standalone autonomous autoposter for @sukhumskiy_vestnik_ (Sukhum, Abkhazia).

Runs outside Claude/Composio (designed for GitHub Actions or local cron):
  python run_autopost.py daily [--dry-run]
  python run_autopost.py progulki [--dry-run]
  python run_autopost.py dadu_reel [--dry-run]

Required env for live publishing:
  IG_ACCESS_TOKEN   Meta Graph API token for @sukhumskiy_vestnik_
Optional env:
  IG_USER_ID        Defaults to 29384741381191902
  GEMINI_API_KEY    Google Gemini API key for news picking & paraphrasing
  IMGBB_API_KEY     Optional fallback image host (otherwise uses git media-staging branch)
"""
import argparse
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
import zipfile

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.signal import lfilter

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import music  # noqa: E402
import render  # noqa: E402
import story  # noqa: E402

STATE_DIR = os.path.join(HERE, "state")
POSTCARD_CACHE = os.path.join(HERE, "postcards_cache")
OUT_DIR = os.path.join(tempfile.gettempdir(), "sukhum_autopost_out")

HANDLE = "@sukhumskiy_vestnik_"
DEFAULT_IG_USER_ID = "29384741381191902"
HASHTAGS = "#Сухум #Абхазия #погодаСухум #Apsny #новостиАбхазии #Sukhum"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
PROGULKI_ZIP = (
    "https://d2ol7oe51mr4n9.cloudfront.net/user_31ajECuzonseKtldFxvWZB0dmf8/"
    "1ef266a5-aa44-4145-bbfc-0bd46ab7bedb.zip"
)

DADU_REPEAT_DAYS = 12
_AD_MARKERS = ("разместим ваше объявление", "Продаёте или ищете", "купи-продай", "купи продай")
_FORBIDDEN_GEO_RE = re.compile(r"[\u10A0-\u10FF]|грузи[яиюей]|сухуми", re.IGNORECASE)

FALLBACK_CATS = {
    "storm": ["downpour", "rain"],
    "downpour": ["rain"],
    "snow": ["cold"],
    "fog": ["overcast"],
    "wind": ["overcast"],
    "warm_sun": ["cool_clear"],
    "cold": ["cool_clear", "overcast"],
    "cool_clear": ["overcast"],
    "overcast": ["cool_clear"],
    "rain": ["overcast"],
}

QUESTIONS = {
    "rain": "Зонт уже приготовили? ☔",
    "downpour": "Кто завтра останется дома? 🌧",
    "storm": "Берегите себя! ⛈",
    "snow": "Снег в Сухуме — верите? ❄️",
    "fog": "Видно будет хоть что-то? 🌫",
    "wind": "Держите шапки! 💨",
    "overcast": "Как вам такая погода? ☁️",
    "cool_clear": "Отличный день для прогулки по набережной! ☀️",
    "cold": "Чем согреваетесь? ☕",
    "warm_sun": "Кто на пляж? 🌴",
}


# ================= утилиты состояния и текста =================
def msk_today():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3))).date()


def _ensure_dirs():
    os.makedirs(STATE_DIR, exist_ok=True)
    os.makedirs(POSTCARD_CACHE, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)


def _ffmpeg_bin():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError("ffmpeg не найден (установите ffmpeg или imageio-ffmpeg)") from exc


def _load_state(name, default):
    path = os.path.join(STATE_DIR, name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_state(name, value):
    os.makedirs(STATE_DIR, exist_ok=True)
    path = os.path.join(STATE_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def clean_caption(text):
    """Удаляет упоминания старого аккаунта, рекламы «купи-продай» и дубли строк."""
    if not text:
        return text
    text = text.replace("@kupiprodai_abh", HANDLE)
    out, seen = [], set()
    for line in text.split("\n"):
        if any(m.lower() in line.lower() for m in _AD_MARKERS):
            continue
        key = line.strip()
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        if not key and out and not out[-1].strip():
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    while out and not out[0].strip():
        out.pop(0)
    return "\n".join(out)


def has_forbidden_geo(text):
    return bool(text and _FORBIDDEN_GEO_RE.search(text))


# ================= погода (Open-Meteo) =================
def _get_json(url, params, tries=5):
    last = None
    for attempt in range(tries):
        try:
            resp = requests.get(url, params=params, timeout=60)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last = exc
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Open-Meteo недоступен: {last}")


def get_weather_today():
    r = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        dict(
            latitude=43.0015,
            longitude=41.0234,
            timezone="Europe/Moscow",
            forecast_days=1,
            current="temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
            daily="temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max",
        ),
    )
    c, d = r["current"], r["daily"]
    return dict(
        date=datetime.date.fromisoformat(d["time"][0]),
        temp=c["temperature_2m"],
        feels=c["apparent_temperature"],
        code=c["weather_code"],
        wind_kmh=c["wind_speed_10m"],
        humidity=c["relative_humidity_2m"],
        tmin=d["temperature_2m_min"][0],
        tmax=d["temperature_2m_max"][0],
        sunrise=d["sunrise"][0][-5:],
        sunset=d["sunset"][0][-5:],
        precip=d["precipitation_probability_max"][0] or 0,
    )


def get_weather_day(day_offset):
    r = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        dict(
            latitude=43.0015,
            longitude=41.0234,
            timezone="Europe/Moscow",
            forecast_days=2,
            current="temperature_2m,weather_code,wind_speed_10m",
            daily="temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,wind_speed_10m_max",
        ),
    )
    d = r["daily"]
    i = day_offset
    w = dict(
        date=datetime.date.fromisoformat(d["time"][i]),
        tmin=d["temperature_2m_min"][i],
        tmax=d["temperature_2m_max"][i],
        code=d["weather_code"][i],
        precip=d["precipitation_probability_max"][i] or 0,
        wind_kmh=d["wind_speed_10m_max"][i],
        today_tmax=d["temperature_2m_max"][0],
    )
    if i == 0:
        w["now"] = r["current"]["temperature_2m"]
        w["code"] = r["current"]["weather_code"]
    return w


# ================= новости + Gemini =================
def _strip_html(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _scan_news(url, pattern, prefix, source):
    html = requests.get(url, headers=UA, timeout=30).text
    out, seen = [], set()
    for m in re.finditer(pattern, html, re.S):
        u = m.group(1)
        u = u if u.startswith("http") else prefix + u
        t = _strip_html(m.group(2))
        if len(t) > 25 and u not in seen and not has_forbidden_geo(t):
            seen.add(u)
            out.append(dict(title=t, url=u, source=source))
    return out


def fetch_headlines():
    items = []
    sources = [
        (
            "https://sputnik-abkhazia.ru/",
            r'<a[^>]+href="((?:https://sputnik-abkhazia\.ru)?/20\d{6}/[^"]+\.html)"[^>]*>(.*?)</a>',
            "https://sputnik-abkhazia.ru",
            "Sputnik Абхазия",
        ),
        (
            "https://abkhazinform.com/",
            r'<a[^>]+href="((?:https://abkhazinform\.com)?/item/[^"]+)"[^>]*>(.*?)</a>',
            "https://abkhazinform.com",
            "Абхазинформ",
        ),
    ]
    for args in sources:
        try:
            items += _scan_news(*args)[:15]
        except Exception as exc:
            print(f"news err {args[3]}: {exc}", file=sys.stderr)
    return items


def fetch_article_lead(url):
    try:
        html = requests.get(url, headers=UA, timeout=30).text
        ps = [_strip_html(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", html, re.S)]
        return " ".join(p for p in ps if len(p) > 60)[:1800]
    except Exception:
        return ""


def _call_gemini(prompt):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
    }
    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(re.search(r"\{.*\}", text, re.S).group(0))


def _truncate_sentence(text, limit):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "…"


def pick_news():
    used = set(_load_state("used_news.json", []))
    candidates = [i for i in fetch_headlines() if i["url"] not in used][:20]
    if not candidates:
        raise RuntimeError("Нет свежих новостей")

    ordered_indices = list(range(len(candidates)))
    try:
        listing = "\n".join(f"{k}. [{i['source']}] {i['title']}" for k, i in enumerate(candidates))
        picked = _call_gemini(
            "Ты редактор городского Instagram-аккаунта о Сухуме (погода + одна новость дня). "
            "Из списка выбери ОДНУ новость, самую интересную жителям и гостям Сухума и Абхазии: "
            "городская жизнь, инфраструктура, культура, спорт, экономика, социальные темы. "
            "Избегай трагедий, криминала, некрологов и острой партийной политики. "
            'Ответь JSON: {"index": число}\n\n' + listing
        )
        if picked and isinstance(picked.get("index"), int):
            idx = max(0, min(picked["index"], len(candidates) - 1))
            ordered_indices = [idx] + [k for k in ordered_indices if k != idx]
    except Exception as exc:
        print(f"Gemini pick fallback: {exc}", file=sys.stderr)

    for idx in ordered_indices:
        it = candidates[idx]
        lead = fetch_article_lead(it["url"])
        if has_forbidden_geo(lead):
            continue
        card, caption = None, None
        try:
            rewritten = _call_gemini(
                "Перескажи новость СВОИМИ словами на русском языке. "
                "Запрещено использовать слова «Грузия», «грузинский», «Сухуми» и грузинский алфавит. "
                "'card': 1 предложение, максимум 130 символов, нейтрально, без кавычек, "
                "не копируй фразы оригинала длиннее 4 слов. "
                "'caption': 2-3 предложения (до 350 символов), своими словами, без оценок. "
                'Ответь JSON: {"card": "...", "caption": "..."}\n\n'
                f"Заголовок: {it['title']}\nТекст: {lead}"
            )
            if rewritten:
                card = rewritten.get("card", "").strip()
                caption = rewritten.get("caption", "").strip()
        except Exception as exc:
            print(f"Gemini rewrite fallback: {exc}", file=sys.stderr)

        if not card or not caption:
            card = _truncate_sentence(it["title"], 130)
            caption = _truncate_sentence(lead or it["title"], 340)

        if has_forbidden_geo(card) or has_forbidden_geo(caption):
            continue
        return dict(it, card=card, caption=caption)

    raise RuntimeError("Не удалось подобрать новость, прошедшую фильтр")


def mark_news_used(url):
    used = _load_state("used_news.json", [])
    if url not in used:
        used.append(url)
    _save_state("used_news.json", used[-300:])


def build_daily_caption(w, n):
    cond, _ = render.describe(w["code"])
    T = render.fmt_temp
    return clean_caption(
        "\n".join(
            [
                f"Погода в Сухуме · {render.date_line(w['date'])}",
                "",
                f"Сейчас {T(w['temp'])}, {cond.lower()}. Днём от {T(w['tmin'])} до {T(w['tmax'])}, "
                f"ветер {w['wind_kmh'] / 3.6:.0f} м/с, вероятность осадков {w['precip']}%.",
                "",
                f"Новость дня: {n['caption']}",
                f"Источник: {n['source']}",
                "",
                HASHTAGS,
            ]
        )
    )


# ================= открытки =================
def pick_postcard():
    with open(os.path.join(HERE, "postcards.json"), encoding="utf-8") as f:
        cards = [x for x in json.load(f) if x.get("enabled", True)]
    rejected = set(_load_state("rejected_postcards.json", []))
    cards = [
        x
        for x in cards
        if x["file"] not in rejected
        and not has_forbidden_geo(x.get("caption", ""))
        and not has_forbidden_geo(x.get("title", ""))
    ]
    used = set(_load_state("used_postcards.json", []))
    fresh = [x for x in cards if x["file"] not in used] or cards
    for card in fresh:
        dst = os.path.join(POSTCARD_CACHE, card["file"])
        if os.path.exists(dst) and os.path.getsize(dst) > 0:
            return card, dst
        try:
            s = requests.Session()
            s.headers["User-Agent"] = "SukhumWeatherCard/1.0 (Instagram sukhumskiy_vestnik_)"
            q = s.get(
                "https://commons.wikimedia.org/w/api.php",
                timeout=30,
                params=dict(action="query", titles=card["title"], prop="imageinfo", iiprop="url", format="json"),
            ).json()
            url = list(q["query"]["pages"].values())[0]["imageinfo"][0]["url"]
            for attempt in range(4):
                r = s.get(url, timeout=60)
                if r.status_code == 200:
                    im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    im.thumbnail((2000, 2000))
                    im.save(dst, quality=92)
                    return card, dst
                time.sleep(8 * (attempt + 1))
        except Exception as exc:
            print(f"postcard err {card['file']}: {exc}", file=sys.stderr)
    raise RuntimeError("Не удалось скачать ни одной открытки")


def mark_postcard_used(filename):
    used = _load_state("used_postcards.json", [])
    used.append(filename)
    _save_state("used_postcards.json", used[-200:])


# ================= Сухумчанин =================
def dadu_category(code, tmax, wind_kmh):
    code = int(code)
    if code >= 95:
        return "storm"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (45, 48):
        return "fog"
    if code in (65, 67, 81, 82):
        return "downpour"
    if 51 <= code <= 67 or code == 80:
        return "rain"
    if wind_kmh >= 36:
        return "wind"
    if code == 3:
        return "cold" if tmax < 6 else "overcast"
    if tmax >= 20:
        return "warm_sun"
    if tmax >= 9:
        return "cool_clear"
    return "cold"


def pick_dadu_clip(category):
    with open(os.path.join(HERE, "sukhumchanin_motion.json"), encoding="utf-8") as f:
        lib = [c for c in json.load(f) if c.get("url") and c.get("enabled", True)]
    used = _load_state("dadu_used.json", {})
    today = msk_today()

    def age(c):
        d = used.get(c["key"])
        return (today - datetime.date.fromisoformat(d)).days if d else 9999

    for cat in [category] + FALLBACK_CATS.get(category, []):
        cands = [c for c in lib if c["weather"] == cat]
        if cands:
            fresh = [c for c in cands if age(c) >= DADU_REPEAT_DAYS] or cands
            return max(fresh, key=age), cat
    return max(lib, key=age), category


def mark_dadu_used(key):
    used = _load_state("dadu_used.json", {})
    used[key] = msk_today().isoformat()
    _save_state("dadu_used.json", used)


def _synth_nature(kind, path, seconds=10, sr=44100):
    rng = np.random.default_rng(msk_today().toordinal())
    n = seconds * sr
    t = np.arange(n) / sr
    lp = lambda x, a: lfilter([a], [1, a - 1], x)
    out = np.zeros((n, 2))
    for ch in (0, 1):
        swell = 0.55 + 0.45 * np.sin(2 * np.pi * (0.11 + 0.02 * ch) * t + rng.uniform(0, 6))
        out[:, ch] += lp(rng.standard_normal(n), 0.05) * swell * 0.5
    if kind in ("rain", "storm"):
        for ch in (0, 1):
            wn = rng.standard_normal(n)
            out[:, ch] += (wn - lp(wn, 0.2)) * 0.12 + lp(rng.standard_normal(n), 0.1) * 0.3
    if kind in ("cloudy", "fog", "storm", "snow"):
        mod = 0.5 + 0.5 * np.sin(2 * np.pi * 0.09 * t) * np.sin(2 * np.pi * 0.05 * t + 1)
        for ch in (0, 1):
            out[:, ch] += lp(rng.standard_normal(n), 0.03) * mod * 0.6
    if kind == "storm":
        i0 = int(2.5 * sr)
        L = n - i0
        tt = np.arange(L) / sr
        r = lp(lp(rng.standard_normal(L), 0.01), 0.02)
        r = r / (np.abs(r).max() + 1e-9) * np.exp(-tt * 0.8) * (1 - np.exp(-tt * 25))
        out[i0:, 0] += r
        out[i0:, 1] += r * 0.9
    f_in, f_out = int(0.4 * sr), int(0.8 * sr)
    env = np.ones(n)
    env[:f_in] = np.linspace(0, 1, f_in)
    env[-f_out:] = np.linspace(1, 0, f_out)
    out *= env[:, None]
    out = out / (np.abs(out).max() + 1e-9) * 0.8
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((out * 32767).astype("<i2").tobytes())
    return path


def _dadu_overlay(W, H, top, date_line, big, line2, path):
    k = W / 1080
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d1, d2 = ImageDraw.Draw(ov), ImageDraw.Draw(sh)
    font_path = os.path.join(HERE, "fonts", "Montserrat.ttf")

    def F(s, w):
        f = ImageFont.truetype(font_path, int(s * k))
        try:
            f.set_variation_by_name(w)
        except Exception:
            pass
        return f

    def txt(y, t, f):
        d2.text((W / 2 + 3 * k, y + 4 * k), t, font=f, fill=(0, 0, 0, 190), anchor="mm")
        d1.text((W / 2, y), t, font=f, fill=(255, 255, 255, 255), anchor="mm")

    txt(150 * k, top, F(30, "SemiBold"))
    txt(200 * k, date_line, F(34, "Medium"))
    txt(350 * k, big, F(150, "ExtraBold"))
    txt(470 * k, line2, F(40, "SemiBold"))
    txt(H - 130 * k, HANDLE, F(30, "SemiBold"))
    sh = sh.filter(ImageFilter.GaussianBlur(6 * k))
    sh.alpha_composite(ov)
    sh.save(path)
    return path


def render_dadu(day_offset, out_path, ff):
    w = get_weather_day(day_offset)
    cond, kind = render.describe(w["code"])
    cat = dadu_category(w["code"], w["tmax"], w["wind_kmh"])
    clip, used_cat = pick_dadu_clip(cat)
    src = os.path.join(HERE, clip["file"])
    if not os.path.isfile(src):
        # Support deployments that fetch only the scripts and manifest.
        src = os.path.join(OUT_DIR, f"dadu_src_{clip['key']}.mp4")
        r = requests.get(clip["url"], timeout=180)
        r.raise_for_status()
        with open(src, "wb") as f:
            f.write(r.content)
    T = render.fmt_temp
    if day_offset == 0:
        top, big = "СУХУМЧАНИН · ПОГОДА СЕГОДНЯ", T(w["now"])
        line2 = f"{cond} · днём {T(w['tmin'])}…{T(w['tmax'])}"
    else:
        top, big = "СУХУМЧАНИН · ПОГОДА НА ЗАВТРА", f"{T(w['tmin'])}…{T(w['tmax'])}"
        line2 = f"{cond} · осадки {w['precip']}%"
    if clip["key"].startswith("sc_"):
        from sukhumchanin_layout import FILTER, banner
        layout = FILTER
        ov = banner(day_offset != 0, f"Сухум, {render.date_line(w['date'])}", big, line2,
                    os.path.join(OUT_DIR, "sc_banner.png"))
    else:
        layout = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[b];"
                  "[b][1:v]overlay=0:0:enable='gte(t,0.3)'[v]")
        ov = _dadu_overlay(1080, 1920, top, f"Сухум, {render.date_line(w['date'])}", big, line2, os.path.join(OUT_DIR, "dadu_ov.png"))
    if clip.get("native_audio"):
        audio_inputs, audio_map = [], "0:a:0"
    else:
        wav = _synth_nature(kind, os.path.join(OUT_DIR, "dadu_sfx.wav"))
        audio_inputs, audio_map = ["-i", wav], "2:a"
    subprocess.run(
        [
            ff, "-y", "-loglevel", "error", "-i", src, "-i", ov, *audio_inputs,
            "-filter_complex", layout,
            "-map", "[v]", "-map", audio_map, "-t", "10", "-c:v", "libx264", "-preset", "ultrafast",
            "-threads", "1", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            "-movflags", "+faststart", out_path,
        ],
        check=True,
    )
    return dict(path=out_path, weather=w, cond=cond, category=used_cat, clip=clip["key"])


# ================= публикация в Instagram Graph API =================
def _ig_config():
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Не задан секрет IG_ACCESS_TOKEN")
    ig_user = os.getenv("IG_USER_ID", DEFAULT_IG_USER_ID).strip() or DEFAULT_IG_USER_ID
    host = os.getenv("IG_API_HOST", "").strip()
    if not host:
        host = "https://graph.instagram.com/v22.0" if token.startswith("IGAA") else "https://graph.facebook.com/v22.0"
    return token, ig_user, host


def _stage_image_public_url(local_jpg_path):
    """Публикует JPEG для image_url без сторонних сервисов (imgbb или orphan-ветка media-staging)."""
    imgbb_key = os.getenv("IMGBB_API_KEY", "").strip()
    if imgbb_key:
        import base64
        with open(local_jpg_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        r = requests.post("https://api.imgbb.com/1/upload", data={"key": imgbb_key, "image": b64, "expiration": 600}, timeout=60)
        r.raise_for_status()
        return r.json()["data"]["url"]

    repo_root = os.path.dirname(HERE)
    remote = subprocess.check_output(["git", "-C", repo_root, "remote", "get-url", "origin"], text=True).strip()
    gh_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    gh_token = os.getenv("GITHUB_TOKEN", "").strip()
    if gh_repo and gh_token:
        push_url = f"https://x-access-token:{gh_token}@github.com/{gh_repo}.git"
    else:
        push_url = remote

    if not gh_repo:
        m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", remote)
        if not m:
            raise RuntimeError("Не удалось определить owner/repo для staging-ветки")
        gh_repo = m.group(1)

    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy2(local_jpg_path, os.path.join(tmp, "post.jpg"))
        subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.name", "github-actions[bot]"], check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
        subprocess.run(["git", "-C", tmp, "add", "post.jpg"], check=True)
        subprocess.run(["git", "-C", tmp, "commit", "-q", "-m", "stage image"], check=True)
        sha = subprocess.check_output(["git", "-C", tmp, "rev-parse", "HEAD"], text=True).strip()
        subprocess.run(["git", "-C", tmp, "push", "--force", push_url, "HEAD:refs/heads/media-staging"], check=True)

    raw_url = f"https://raw.githubusercontent.com/{gh_repo}/{sha}/post.jpg"
    for _ in range(15):
        head = requests.head(raw_url, timeout=15)
        if head.status_code == 200:
            return raw_url
        time.sleep(2)
    raise RuntimeError(f"Staging image недоступен: {raw_url}")


def _wait_container(host, cid, token, timeout_s=300):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = requests.get(f"{host}/{cid}", params={"fields": "status_code,status", "access_token": token}, timeout=30)
        r.raise_for_status()
        d = r.json()
        st = d.get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG container {cid} failed: {d}")
        time.sleep(5)
    raise RuntimeError(f"Timeout waiting for IG container {cid}")


def _publish_container(host, ig_user, cid, token):
    _wait_container(host, cid, token)
    pub = requests.post(
        f"{host}/{ig_user}/media_publish",
        data={"creation_id": cid, "access_token": token},
        timeout=60,
    )
    pub.raise_for_status()
    mid = pub.json()["id"]
    meta = requests.get(f"{host}/{mid}", params={"fields": "id,permalink", "access_token": token}, timeout=30)
    permalink = meta.json().get("permalink") if meta.ok else None
    return {"id": mid, "permalink": permalink}


def ig_publish_photo(jpg_path, caption):
    token, ig_user, host = _ig_config()
    image_url = _stage_image_public_url(jpg_path)
    r = requests.post(
        f"{host}/{ig_user}/media",
        data={"image_url": image_url, "caption": clean_caption(caption), "access_token": token},
        timeout=60,
    )
    r.raise_for_status()
    return _publish_container(host, ig_user, r.json()["id"], token)


def ig_publish_video(mp4_path, media_type, caption=None, share_to_feed=True, thumb_offset=None):
    token, ig_user, host = _ig_config()
    params = {
        "upload_type": "resumable",
        "media_type": media_type,
        "access_token": token,
    }
    if caption:
        params["caption"] = clean_caption(caption)
    if media_type == "REELS":
        params["share_to_feed"] = "true" if share_to_feed else "false"
        if thumb_offset is not None:
            params["thumb_offset"] = str(thumb_offset)

    init = requests.post(f"{host}/{ig_user}/media", data=params, timeout=60)
    init.raise_for_status()
    j = init.json()
    cid = j["id"]
    upload_uri = j.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v22.0/{cid}"

    size = os.path.getsize(mp4_path)
    with open(mp4_path, "rb") as f:
        up = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(size),
            },
            data=f,
            timeout=300,
        )
    up.raise_for_status()
    return _publish_container(host, ig_user, cid, token)


# ================= 3 сценария запуска =================
def run_daily(dry_run=False):
    _ensure_dirs()
    ff = _ffmpeg_bin()
    w = get_weather_today()
    n = pick_news()
    data = dict(w, news_text=n["card"], news_source=n["source"], handle=HANDLE)
    cond, kind = render.describe(w["code"])
    stamp = w["date"].isoformat()

    post_jpg = os.path.join(OUT_DIR, f"post_{stamp}.jpg")
    render.render_post(data, post_jpg)
    caption = build_daily_caption(w, n)

    card, card_path = pick_postcard()
    story_jpg = os.path.join(OUT_DIR, f"story_{stamp}.jpg")
    story.render_story(data, cond, kind, card_path, card["caption"], story_jpg)
    wav = music.make_waltz(
        os.path.join(OUT_DIR, f"story_{stamp}.wav"),
        seed=w["date"].toordinal(),
        mood="major" if kind in ("clear", "partly") else "minor",
    )
    story_mp4 = music.story_video(story_jpg, wav, os.path.join(OUT_DIR, f"story_{stamp}.mp4"), ffmpeg=ff)

    dadu_mp4 = os.path.join(OUT_DIR, f"dadu_story_{stamp}.mp4")
    dadu_res = render_dadu(0, dadu_mp4, ff)

    summary = {
        "mode": "daily",
        "date": stamp,
        "news": n["title"],
        "postcard": card["file"],
        "dadu_clip": dadu_res["clip"],
        "caption": caption,
        "files": {"post": post_jpg, "story": story_mp4, "dadu_story": dadu_mp4},
    }
    if dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary

    res = {
        "post": ig_publish_photo(post_jpg, caption),
        "dadu": ig_publish_video(dadu_mp4, "STORIES"),
        "story": ig_publish_video(story_mp4, "STORIES"),
    }
    mark_news_used(n["url"])
    mark_postcard_used(card["file"])
    mark_dadu_used(dadu_res["clip"])
    summary["published"] = res
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def run_progulki(dry_run=False):
    _ensure_dirs()
    done = _load_state("progulki_done.json", [])
    nxt = next((i for i in range(1, 31) if i not in done), None)
    if nxt is None:
        out = {"mode": "progulki", "status": "finished", "done": len(done)}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return out

    with open(os.path.join(HERE, "progulki_captions.json"), encoding="utf-8") as f:
        caps = json.load(f)
    caption = clean_caption(caps[str(nxt)])

    mp4_name = f"Progulki_{nxt:02d}.mp4"
    mp4_path = os.path.join(OUT_DIR, mp4_name)
    if not os.path.exists(mp4_path):
        zip_path = os.path.join(OUT_DIR, "progulki_all.zip")
        if not os.path.exists(zip_path):
            with requests.get(PROGULKI_ZIP, stream=True, timeout=300) as r:
                r.raise_for_status()
                with open(zip_path, "wb") as f:
                    for ch in r.iter_content(1 << 20):
                        f.write(ch)
        with zipfile.ZipFile(zip_path) as zf:
            with zf.open(mp4_name) as src, open(mp4_path, "wb") as dst:
                shutil.copyfileobj(src, dst)

    summary = {"mode": "progulki", "episode": nxt, "left": 30 - len(done) - 1, "file": mp4_path, "caption": caption}
    if dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary

    res = ig_publish_video(mp4_path, "REELS", caption=caption, share_to_feed=True, thumb_offset=2000)
    done.append(nxt)
    _save_state("progulki_done.json", done)
    summary["published"] = res
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def run_dadu_reel(dry_run=False):
    _ensure_dirs()
    ff = _ffmpeg_bin()
    stamp = msk_today().isoformat()
    mp4_path = os.path.join(OUT_DIR, f"dadu_reel_{stamp}.mp4")
    res = render_dadu(1, mp4_path, ff)
    w = res["weather"]
    T = render.fmt_temp
    lines = [
        f"Сухумчанин — погода в Сухуме на завтра, {render.date_line(w['date'])}",
        "",
        f"{res['cond']}, от {T(w['tmin'])} до {T(w['tmax'])}, вероятность осадков {w['precip']}%, "
        f"ветер до {w['wind_kmh'] / 3.6:.0f} м/с.",
    ]
    if (w["today_tmax"] - w["tmin"] >= 6) or (w["tmax"] - w["tmin"] >= 6):
        lines.append("Утром холодно — одевайтесь теплее.")
    lines += ["", QUESTIONS.get(res["category"], ""), "", HASHTAGS + " #Сухумчанин"]
    caption = clean_caption("\n".join(lines))

    summary = {
        "mode": "dadu_reel",
        "date": w["date"].isoformat(),
        "clip": res["clip"],
        "category": res["category"],
        "file": mp4_path,
        "caption": caption,
    }
    if dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary

    pub = ig_publish_video(mp4_path, "REELS", caption=caption, share_to_feed=True, thumb_offset=3000)
    mark_dadu_used(res["clip"])
    summary["published"] = pub
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description="Autopost runner for @sukhumskiy_vestnik_")
    parser.add_argument("mode", choices=["daily", "progulki", "dadu_reel"])
    parser.add_argument("--dry-run", action="store_true", help="Render and prepare without publishing or saving state")
    args = parser.parse_args()
    if args.mode == "daily":
        run_daily(dry_run=args.dry_run)
    elif args.mode == "progulki":
        run_progulki(dry_run=args.dry_run)
    else:
        run_dadu_reel(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
