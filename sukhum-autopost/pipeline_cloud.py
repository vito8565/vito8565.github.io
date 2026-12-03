"""Облачный конвейер для Composio workbench: «Погода в Сухуме + новость дня» → Instagram @sukhumskiy_vestnik_ («Сухумскій Вѣстникъ», бывший @kupiprodai_abh).

Запуск в workbench (каждый раз, песочница может быть чистой):
    import requests; exec(requests.get("https://raw.githubusercontent.com/vito8565/vito8565.github.io/main/sukhum-autopost/pipeline_cloud.py", timeout=60).text)
    out = prepare_daily()          # пост + видеосторис, превью-ссылки
    res = publish_pending()        # публикация (только после «да» пользователя)
    out = prepare_reel_only();  publish_reel_pending()

Использует хелперы workbench: invoke_llm, upload_local_file, run_composio_tool.
"""
import os, re, json, sys, io, time, datetime, subprocess, importlib.util
import requests

RAW = "https://raw.githubusercontent.com/vito8565/vito8565.github.io/main/sukhum-autopost/"
BASE = "/mnt/files/sukhum"
OUTD = "/tmp/sukhum_out"
IG_USER = "29384741381191902"
HANDLE = "@sukhumskiy_vestnik_"
# 03.12.2026: объявления «купи-продай» убраны из подписей (решение Vito: сначала новости,
# объявления — когда вырастет аудитория). Переменная оставлена пустой для совместимости с vestnik_patch.
AD_LINE = ""
_AD_MARKERS = ("разместим ваше объявление", "Продаёте или ищете", "купи-продай", "купи продай")


def clean_caption(text):
    """Убирает строку объявлений и старый адрес, схлопывает лишние пустые строки и повторы."""
    if not text:
        return text
    text = text.replace("@kupiprodai_abh", "@sukhumskiy_vestnik_")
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
HASHTAGS = "#Сухум #Абхазия #погодаСухум #Apsny #новостиАбхазии #Sukhum"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
FILES = ["render.py", "story.py", "music.py", "postcards.json", "dadu_library.json",
         "fonts/Montserrat.ttf", "fonts/Lora_400Regular_Italic.ttf", "fonts/Lora_500Medium.ttf",
         "fonts/Lora_700Bold.ttf", "fonts/PlayfairDisplay_900Black_Italic.ttf"]


# ================= окружение =================
def bootstrap(force=False):
    """Скачивает код и шрифты с GitHub в песочницу (если их нет), готовит ffmpeg."""
    for d in (BASE, BASE + "/fonts", BASE + "/postcards", OUTD):
        os.makedirs(d, exist_ok=True)
    for f in FILES:
        p = os.path.join(BASE, f)
        small = f.endswith((".py", ".json"))  # код и списки обновляем всегда, шрифты — один раз
        if force or small or not os.path.exists(p) or os.path.getsize(p) == 0:
            r = requests.get(RAW + f, timeout=60)
            r.raise_for_status()
            open(p, "wb").write(r.content)
    try:
        import imageio_ffmpeg  # noqa
    except ImportError:
        subprocess.run("pip install -q imageio-ffmpeg", shell=True)
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _load(name):
    spec = importlib.util.spec_from_file_location(name, f"{BASE}/{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _state(name, default):
    try:
        return json.load(open(f"{BASE}/{name}", encoding="utf-8"))
    except Exception:
        return default


def _save(name, value):
    json.dump(value, open(f"{BASE}/{name}", "w", encoding="utf-8"), ensure_ascii=False)


# ================= погода =================
def _get_json(url, params, tries=5):
    """Open-Meteo иногда отвечает медленно — повторяем запрос."""
    last = None
    for a in range(tries):
        try:
            return requests.get(url, params=params, timeout=60).json()
        except Exception as e:
            last = e
            time.sleep(5 * (a + 1))
    raise RuntimeError(f"погода недоступна: {last}")


def get_weather():
    r = _get_json("https://api.open-meteo.com/v1/forecast", dict(
        latitude=43.0015, longitude=41.0234, timezone="Europe/Moscow", forecast_days=1,
        current="temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        daily="temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max"))
    c, d = r["current"], r["daily"]
    return dict(date=datetime.date.fromisoformat(d["time"][0]), temp=c["temperature_2m"],
                feels=c["apparent_temperature"], code=c["weather_code"], wind_kmh=c["wind_speed_10m"],
                humidity=c["relative_humidity_2m"], tmin=d["temperature_2m_min"][0],
                tmax=d["temperature_2m_max"][0], sunrise=d["sunrise"][0][-5:], sunset=d["sunset"][0][-5:],
                precip=d["precipitation_probability_max"][0] or 0)


# ================= новости =================
def _strip(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _scan(url, pattern, prefix, source):
    html = requests.get(url, headers=UA, timeout=30).text
    out, seen = [], set()
    for m in re.finditer(pattern, html, re.S):
        u = m.group(1)
        u = u if u.startswith("http") else prefix + u
        t = _strip(m.group(2))
        if len(t) > 25 and u not in seen:
            seen.add(u)
            out.append(dict(title=t, url=u, source=source))
    return out


def headlines():
    items = []
    for args in [("https://sputnik-abkhazia.ru/", r'<a[^>]+href="((?:https://sputnik-abkhazia\.ru)?/20\d{6}/[^"]+\.html)"[^>]*>(.*?)</a>',
                  "https://sputnik-abkhazia.ru", "Sputnik Абхазия"),
                 ("https://abkhazinform.com/", r'<a[^>]+href="((?:https://abkhazinform\.com)?/item/[^"]+)"[^>]*>(.*?)</a>',
                  "https://abkhazinform.com", "Абхазинформ")]:
        try:
            items += _scan(*args)[:15]
        except Exception as e:
            print("news err", args[3], e)
    return items


def article_lead(url):
    try:
        html = requests.get(url, headers=UA, timeout=30).text
        ps = [_strip(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", html, re.S)]
        return " ".join(p for p in ps if len(p) > 60)[:1500]
    except Exception:
        return ""


def _json(txt):
    return json.loads(re.search(r"\{.*\}", txt, re.S).group(0))


def pick_news():
    used = set(_state("used_news.json", []))
    items = [i for i in headlines() if i["url"] not in used][:20]
    if not items:
        raise RuntimeError("нет свежих новостей")
    listing = "\n".join(f"{k}. [{i['source']}] {i['title']}" for k, i in enumerate(items))
    res, err = invoke_llm("Ты редактор городского Instagram-аккаунта о Сухуме (погода + одна новость дня). "
        "Из списка заголовков абхазских СМИ выбери ОДНУ новость, самую интересную жителям и гостям Сухума/Абхазии: "
        "городская жизнь, инфраструктура, культура, спорт, экономика, социальные темы. "
        "Избегай трагедий, криминала, некрологов и острой партийной политики, если есть альтернатива. "
        'Ответь ТОЛЬКО JSON: {"index": число}\n\n' + listing)
    idx = 0 if err else int(_json(res)["index"])
    it = items[max(0, min(idx, len(items) - 1))]
    lead = article_lead(it["url"])
    res2, err2 = invoke_llm("Перескажи новость СВОИМИ словами. 'card': 1 предложение, максимум 130 символов, нейтрально, "
        "без кавычек, не копируй фразы оригинала длиннее 4 слов. 'caption': 2-3 предложения подробнее (до 350 символов), "
        'тоже своими словами, без оценок. Ответь ТОЛЬКО JSON: {"card": "...", "caption": "..."}\n\n'
        + f"Заголовок: {it['title']}\nТекст: {lead}")
    if err2:
        raise RuntimeError(err2)
    j = _json(res2)
    return dict(it, card=j["card"].strip(), caption=j["caption"].strip())


def mark_used(url):
    u = _state("used_news.json", [])
    u.append(url)
    _save("used_news.json", u[-300:])


def build_caption(render, w, n):
    cond, _ = render.describe(w["code"])
    T = render.fmt_temp
    return "\n".join([
        f"Погода в Сухуме · {render.date_line(w['date'])}", "",
        f"Сейчас {T(w['temp'])}, {cond.lower()}. Днём от {T(w['tmin'])} до {T(w['tmax'])}, "
        f"ветер {w['wind_kmh'] / 3.6:.0f} м/с, вероятность осадков {w['precip']}%.", "",
        f"Новость дня: {n['caption']}", f"Источник: {n['source']}", "",
        HASHTAGS])


# ================= открытки (качаются по одной, по требованию) =================
def pick_postcard():
    idx = [x for x in json.load(open(f"{BASE}/postcards.json", encoding="utf-8")) if x.get("enabled", True)]
    rejected = set(_state("rejected_postcards.json", []))
    idx = [x for x in idx if x["file"] not in rejected]
    used = _state("used_postcards.json", [])
    fresh = [x for x in idx if x["file"] not in used] or idx
    for x in fresh:
        dst = f"{BASE}/postcards/{x['file']}"
        if os.path.exists(dst):
            return x
        try:
            s = requests.Session()
            s.headers["User-Agent"] = "SukhumWeatherCard/1.0 (Instagram sukhumskiy_vestnik_)"
            q = s.get("https://commons.wikimedia.org/w/api.php", timeout=30, params=dict(
                action="query", titles=x["title"], prop="imageinfo", iiprop="url", format="json")).json()
            url = list(q["query"]["pages"].values())[0]["imageinfo"][0]["url"]
            for attempt in range(4):
                r = s.get(url, timeout=60)
                if r.status_code == 200:
                    from PIL import Image
                    im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    im.thumbnail((2000, 2000))
                    im.save(dst, quality=92)
                    return x
                time.sleep(8 * (attempt + 1))
        except Exception as e:
            print("postcard err", x["file"], e)
    raise RuntimeError("не удалось скачать ни одной открытки")


def reject_postcard(file):
    r = _state("rejected_postcards.json", [])
    r.append(file)
    _save("rejected_postcards.json", r)


# ================= сборка =================
def _upload(path):
    up, err = upload_local_file(path)
    if err:
        raise RuntimeError(err)
    up = up.get("data", up)
    return dict(name=os.path.basename(path), s3key=up["s3key"], s3_url=up["s3_url"])


def prepare_daily(dadu_sound_urls=None):
    ff = bootstrap()
    render, story, music = _load("render"), _load("story"), _load("music")
    w = get_weather()
    n = pick_news()
    data = dict(w, news_text=n["card"], news_source=n["source"], handle=HANDLE)
    cond, kind = render.describe(w["code"])
    stamp = w["date"].isoformat()
    out = dict(date=stamp, caption=clean_caption(build_caption(render, w, n)), news_url=n["url"], news_title=n["title"], card=n["card"])
    out["post"] = _upload(render.render_post(data, f"{OUTD}/post_{stamp}.jpg"))
    card = pick_postcard()
    sj = story.render_story(data, cond, kind, f"{BASE}/postcards/{card['file']}", card["caption"], f"{OUTD}/story_{stamp}.jpg")
    wav = music.make_waltz(f"{OUTD}/story_{stamp}.wav", seed=w["date"].toordinal(),
                           mood="major" if kind in ("clear", "partly") else "minor")
    out["story"] = _upload(music.story_video(sj, wav, f"{OUTD}/story_{stamp}.mp4", ffmpeg=ff))
    out["story_preview"] = _upload(sj)
    out["postcard"] = card["file"]
    out["postcard_caption"] = card["caption"]
    try:
        dd = render_dadu(0, f"{OUTD}/dadu_story_{stamp}.mp4", dadu_sound_urls)
        out["dadu_story"] = _upload(dd["path"])
        out["dadu_clip"] = dd["clip"]
        out["dadu_sound"] = dd["sound"]
    except Exception as e:
        print("Дадука (сторис) не собран:", e)
    _save("pending_daily.json", out)
    return out


def prepare_reel_only():
    ff = bootstrap()
    render = _load("render")
    w = get_weather()
    n = pick_news()
    data = dict(w, news_text=n["card"], news_source=n["source"], handle=HANDLE)
    stamp = w["date"].isoformat()
    out = dict(date=stamp, caption=clean_caption(build_caption(render, w, n)), news_url=n["url"], news_title=n["title"], card=n["card"])
    out["reel"] = _upload(render.render_reel(data, f"{OUTD}/reel_{stamp}.mp4", ffmpeg=ff))
    _save("pending_reel.json", out)
    return out


# ================= публикация =================
def _publish(container_args):
    if container_args.get("caption"):
        container_args = dict(container_args, caption=clean_caption(container_args["caption"]))
    r, err = run_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA", dict(ig_user_id=IG_USER, **container_args))
    if err or not r.get("data", {}).get("id"):
        raise RuntimeError(f"container: {err or r}")
    r2, err2 = run_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH",
                                 dict(ig_user_id=IG_USER, creation_id=r["data"]["id"], max_wait_seconds=240))
    if err2 or not r2.get("data", {}).get("id"):
        raise RuntimeError(f"publish: {err2 or r2}")
    mid = r2["data"]["id"]
    m, _ = run_composio_tool("INSTAGRAM_GET_IG_MEDIA", dict(ig_media_id=mid, fields="id,permalink"))
    return dict(id=mid, permalink=(m or {}).get("data", {}).get("permalink"))


def publish_pending(parts=("post", "dadu", "story")):
    p = _state("pending_daily.json", None)
    if not p:
        raise RuntimeError("нечего публиковать — сначала prepare_daily()")
    res = {}
    if "post" in parts:
        res["post"] = _publish(dict(caption=p["caption"], image_file=dict(
            name=p["post"]["name"], mimetype="image/jpeg", s3key=p["post"]["s3key"])))
        mark_used(p["news_url"])
    if "dadu" in parts and p.get("dadu_story"):
        res["dadu"] = _publish(dict(media_type="STORIES", video_file=dict(
            name=p["dadu_story"]["name"], mimetype="video/mp4", s3key=p["dadu_story"]["s3key"])))
        mark_dadu_used(p["dadu_clip"])
    if "story" in parts:
        res["story"] = _publish(dict(media_type="STORIES", video_file=dict(
            name=p["story"]["name"], mimetype="video/mp4", s3key=p["story"]["s3key"])))
        u = _state("used_postcards.json", [])
        u.append(p["postcard"])
        _save("used_postcards.json", u)
    return res


def publish_reel_pending():
    p = _state("pending_reel.json", None)
    if not p:
        raise RuntimeError("нечего публиковать — сначала prepare_reel_only()")
    r = _publish(dict(media_type="REELS", share_to_feed=True, caption=p["caption"], video_file=dict(
        name=p["reel"]["name"], mimetype="video/mp4", s3key=p["reel"]["s3key"])))
    mark_used(p["news_url"])
    return r


# ================= Дадука Абзи: ролики-реакции на погоду =================
# Библиотека роликов (MAGI-2, 10 c, 1080x1920, без звука) — dadu_library.json в репозитории.
DADU_REPEAT_DAYS = 12


def _weather_day(day_offset):
    """Погода на сегодня (0) или завтра (1): мин/макс, код, осадки, ветер."""
    r = _get_json("https://api.open-meteo.com/v1/forecast", dict(
        latitude=43.0015, longitude=41.0234, timezone="Europe/Moscow", forecast_days=2,
        current="temperature_2m,weather_code,wind_speed_10m",
        daily="temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,wind_speed_10m_max"))
    d = r["daily"]
    i = day_offset
    w = dict(date=datetime.date.fromisoformat(d["time"][i]), tmin=d["temperature_2m_min"][i],
             tmax=d["temperature_2m_max"][i], code=d["weather_code"][i],
             precip=d["precipitation_probability_max"][i] or 0, wind_kmh=d["wind_speed_10m_max"][i])
    if i == 0:
        w["now"] = r["current"]["temperature_2m"]
        w["code"] = r["current"]["weather_code"]
    return w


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


FALLBACK = {"storm": ["downpour", "rain"], "downpour": ["rain"], "snow": ["cold"], "fog": ["overcast"],
            "wind": ["overcast"], "warm_sun": ["cool_clear"], "cold": ["cool_clear", "overcast"],
            "cool_clear": ["overcast"], "overcast": ["cool_clear"], "rain": ["overcast"]}


def pick_dadu_clip(category):
    lib = json.load(open(f"{BASE}/dadu_library.json", encoding="utf-8"))
    lib = [c for c in lib if c.get("url") and c.get("enabled", True)]
    used = _state("dadu_used.json", {})
    today = datetime.date.today()

    def age(c):
        d = used.get(c["key"])
        return (today - datetime.date.fromisoformat(d)).days if d else 9999

    for cat in [category] + FALLBACK.get(category, []):
        cands = [c for c in lib if c["weather"] == cat]
        if cands:
            fresh = [c for c in cands if age(c) >= DADU_REPEAT_DAYS] or cands
            return max(fresh, key=age)
    return max(lib, key=age)


def mark_dadu_used(key):
    u = _state("dadu_used.json", {})
    u[key] = datetime.date.today().isoformat()
    _save("dadu_used.json", u)


# ---------- звуки природы и окружения (Epidemic Sound через Higgsfield) ----------
# Лицензия: одно скачивание = один трек в одном видео. Поэтому для КАЖДОГО ролика
# сессия заново вызывает Higgsfield download_sound_effect и передаёт свежие ссылки в sound_urls.
SFX = {
    "rain": "epidemic_sound:9c2dae4d-620a-4e8b-9861-041dcfabea07",       # дождь по асфальту
    "downpour": "epidemic_sound:52cef977-d1b5-4010-9375-1e08fb6f1580",   # ливень
    "storm": "epidemic_sound:9c6dfeb9-cf5a-4673-9343-816db869db16",      # ливень и раскаты грома
    "wind": "epidemic_sound:df518cd5-5405-4789-a889-165634db5ca6",       # порывы ветра у моря
    "sea": "epidemic_sound:daca59ee-59fe-4460-88de-d8860393da63",        # волны и чайки
    "cafe": "epidemic_sound:eb67f0cb-52ee-4fae-8ace-497a65bd4465",       # уличное кафе
    "market": "epidemic_sound:0741ffd6-8d51-444e-8e81-a21785216c04",     # рынок
    "park": "epidemic_sound:0dfe0078-4495-4c93-b475-6a5c10010fe3",       # птицы в парке
    "hill": "epidemic_sound:5e151bb2-9b1b-4a96-910a-45225eaf501b",       # птицы и ветер в деревьях
    "fog": "epidemic_sound:d01b50e8-4eb9-4c0c-be2f-9e7fa086ff80",        # тихая гавань утром
    "snow": "epidemic_sound:9ce683d4-f395-4c88-8e30-0acf8eb6efb6",       # тихий зимний ветер
}
LOC_SFX = {"promenade": "sea", "pier": "sea", "lighthouse": "sea", "colonnade": "sea", "beach": "sea",
           "cafe": "cafe", "market": "market", "botanical": "park", "city_view": "hill"}
WEATHER_SFX = {"rain": "rain", "downpour": "downpour", "storm": "storm", "wind": "wind", "fog": "fog", "snow": "snow"}


def dadu_sounds(clip):
    """Слои звука для ролика: [(sfx_key, громкость)]."""
    loc = LOC_SFX.get(clip.get("location"), "sea")
    w = WEATHER_SFX.get(clip["weather"])
    if w:
        layers = [(w, 1.0)]
        if loc != "sea" or w in ("rain", "fog"):
            layers.append((loc, 0.35))
        return layers
    return [(loc, 1.0)]  # пасмурно / ясно / тепло / холодно — звук места


def plan_dadu(day_offset):
    """Шаг 1: выбрать ролик и звуки. Возвращает sound_ids — их нужно скачать через Higgsfield download_sound_effect."""
    bootstrap()
    w = _weather_day(day_offset)
    cat = dadu_category(w["code"], w["tmax"], w["wind_kmh"])
    clip = pick_dadu_clip(cat)
    layers = dadu_sounds(clip)
    plan = dict(date=datetime.date.today().isoformat(), day_offset=day_offset, clip=clip["key"], category=cat,
                layers=[dict(key=k, gain=g, sound_id=SFX[k]) for k, g in layers])
    _save(f"dadu_plan_{day_offset}.json", plan)
    return dict(clip=clip["key"], category=cat, sound_ids=[l["sound_id"] for l in plan["layers"]])


def _dadu_audio(ff, plan, kind, sound_urls, path):
    """Микс звуков (без музыки). Если ссылок нет — синтез погоды кодом."""
    if sound_urls:
        ins, filt = [], []
        for i, (layer, url) in enumerate(zip(plan["layers"], sound_urls)):
            mp3 = f"{OUTD}/sfx_{i}.mp3"
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            open(mp3, "wb").write(r.content)
            ins += ["-ss", "2", "-t", "11", "-i", mp3]
            filt.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,volume={layer['gain']}[a{i}]")
        n = len(ins) // 6
        mix = "".join(f"[a{i}]" for i in range(n))
        filt.append(f"{mix}amix=inputs={n}:normalize=0:duration=longest,atrim=0:10,"
                    f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.4,afade=t=out:st=9.2:d=0.8[out]")
        subprocess.run([ff, "-y", "-loglevel", "error", *ins, "-filter_complex", ";".join(filt),
                        "-map", "[out]", "-ar", "44100", path], check=True)
        return path
    return _synth_nature(kind, path)


def _synth_nature(kind, path, seconds=10, sr=44100):
    """Запасной звук без музыки: море, дождь, ветер, гром — синтез кодом."""
    import numpy as np, wave
    from scipy.signal import lfilter
    rng = np.random.default_rng(datetime.date.today().toordinal())
    n = seconds * sr
    t = np.arange(n) / sr
    lp = lambda x, a: lfilter([a], [1, a - 1], x)
    out = np.zeros((n, 2))
    for ch in (0, 1):  # море: медленные волны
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
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes((out * 32767).astype("<i2").tobytes())
    return path


def _dadu_overlay(W, H, top, date_line, big, line2, path):
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
    k = W / 1080
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d1, d2 = ImageDraw.Draw(ov), ImageDraw.Draw(sh)

    def F(s, w):
        f = ImageFont.truetype(f"{BASE}/fonts/Montserrat.ttf", int(s * k))
        f.set_variation_by_name(w)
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


def render_dadu(day_offset, out_path, sound_urls=None):
    """day_offset 0 — сторис «сегодня», 1 — Reels «на завтра». sound_urls — свежие ссылки Epidemic Sound
    в порядке plan_dadu()['sound_ids']; без них звук погоды синтезируется кодом."""
    ff = bootstrap()
    render = _load("render")
    w = _weather_day(day_offset)
    cond, kind = render.describe(w["code"])
    plan = _state(f"dadu_plan_{day_offset}.json", None)
    if not plan or plan.get("date") != datetime.date.today().isoformat():
        plan_dadu(day_offset)
        plan = _state(f"dadu_plan_{day_offset}.json", None)
    lib = {c["key"]: c for c in json.load(open(f"{BASE}/dadu_library.json", encoding="utf-8"))}
    clip, cat = lib[plan["clip"]], plan["category"]
    src = f"{OUTD}/dadu_{clip['key']}.mp4"
    if not os.path.exists(src):
        r = requests.get(clip["url"], timeout=180)
        r.raise_for_status()
        open(src, "wb").write(r.content)
    T = render.fmt_temp
    if day_offset == 0:
        top, big = "ДАДУКА АБЗИ · ПОГОДА СЕГОДНЯ", T(w["now"])
        line2 = f"{cond} · днём {T(w['tmin'])}…{T(w['tmax'])}"
    else:
        top, big = "ДАДУКА АБЗИ · ПОГОДА НА ЗАВТРА", f"{T(w['tmin'])}…{T(w['tmax'])}"
        line2 = f"{cond} · осадки {w['precip']}%"
    ov = _dadu_overlay(1080, 1920, top, f"Сухум, {render.date_line(w['date'])}", big, line2, f"{OUTD}/dadu_ov.png")
    if sound_urls and len(sound_urls) != len(plan["layers"]):
        print("число ссылок не совпадает с планом — синтез звука")
        sound_urls = None
    wav = _dadu_audio(ff, plan, kind, sound_urls, f"{OUTD}/dadu.wav")
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", src, "-i", ov, "-i", wav, "-filter_complex",
                    "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[b];"
                    "[b][1:v]overlay=0:0:enable='gte(t,0.3)'[v]",
                    "-map", "[v]", "-map", "2:a", "-t", "10", "-c:v", "libx264", "-preset", "ultrafast",
                    "-threads", "1", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    "-movflags", "+faststart", out_path], check=True)
    return dict(path=out_path, weather=w, cond=cond, category=cat, clip=clip["key"],
                sound="epidemic" if sound_urls else "synth")


QUESTIONS = {"rain": "Зонт уже приготовили? ☔", "downpour": "Кто завтра останется дома? 🌧", "storm": "Берегите себя! ⛈",
             "snow": "Снег в Сухуме — верите? ❄️", "fog": "Видно будет хоть что-то? 🌫", "wind": "Держите шапки! 💨",
             "overcast": "Как вам такая погода? ☁️", "cool_clear": "Отличный день для прогулки по набережной! ☀️",
             "cold": "Чем согреваетесь? ☕", "warm_sun": "Кто на пляж? 🌴"}


def prepare_dadu_reel(sound_urls=None):
    stamp = datetime.date.today().isoformat()
    res = render_dadu(1, f"{OUTD}/dadu_reel_{stamp}.mp4", sound_urls)
    w, render = res["weather"], _load("render")
    T = render.fmt_temp
    caption = "\n".join([
        f"Дадука Абзи — погода в Сухуме на завтра, {render.date_line(w['date'])}", "",
        f"{res['cond']}, от {T(w['tmin'])} до {T(w['tmax'])}, вероятность осадков {w['precip']}%, "
        f"ветер до {w['wind_kmh'] / 3.6:.0f} м/с.", "",
        QUESTIONS.get(res["category"], ""), "", HASHTAGS + " #ДадукаАбзи"])
    out = dict(caption=clean_caption(caption), clip=res["clip"], category=res["category"], sound=res["sound"],
               reel=_upload(res["path"]))
    _save("pending_dadu_reel.json", out)
    return out


def publish_dadu_reel_pending():
    p = _state("pending_dadu_reel.json", None)
    if not p:
        raise RuntimeError("нечего публиковать — сначала prepare_dadu_reel()")
    r = _publish(dict(media_type="REELS", share_to_feed=True, caption=p["caption"], thumb_offset=3000,
                      video_file=dict(name=p["reel"]["name"], mimetype="video/mp4", s3key=p["reel"]["s3key"])))
    mark_dadu_used(p["clip"])
    return r
