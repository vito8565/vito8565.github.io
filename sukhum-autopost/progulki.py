"""Рубрика «Прогулки по старому Сухуму» — 30 готовых Reels, публикация по одному через день.
Запуск в Composio workbench ПОСЛЕ exec(pipeline_cloud.py) (нужны BASE, _upload, _publish, _state, _save).
Ролики: архив на CDN Higgsfield (30 mp4), подписи: progulki_captions.json в этом репозитории."""
import json, os, zipfile, requests

PROGULKI_ZIP = "https://d2ol7oe51mr4n9.cloudfront.net/user_31ajECuzonseKtldFxvWZB0dmf8/1ef266a5-aa44-4145-bbfc-0bd46ab7bedb.zip"
PROGULKI_CAPS = "https://raw.githubusercontent.com/vito8565/vito8565.github.io/main/sukhum-autopost/progulki_captions.json"
PDIR = f"{BASE}/progulki"


def progulki_fetch():
    os.makedirs(PDIR, exist_ok=True)
    if len([f for f in os.listdir(PDIR) if f.endswith(".mp4")]) < 30:
        z = f"{PDIR}/all.zip"
        with requests.get(PROGULKI_ZIP, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(z, "wb") as f:
                for ch in r.iter_content(1 << 20):
                    f.write(ch)
        zipfile.ZipFile(z).extractall(PDIR)
        os.remove(z)
    return sorted(f for f in os.listdir(PDIR) if f.endswith(".mp4"))


def progulki_next():
    done = _state("progulki_done.json", [])
    nxt = next((n for n in range(1, 31) if n not in done), None)
    return nxt, done


def publish_progulki_next():
    n, done = progulki_next()
    if n is None:
        return {"status": "finished", "done": len(done)}
    progulki_fetch()
    caps = requests.get(PROGULKI_CAPS, timeout=60).json()
    path = f"{PDIR}/Progulki_{n:02d}.mp4"
    up = _upload(path)
    r = _publish(dict(media_type="REELS", share_to_feed=True, caption=caps[str(n)], thumb_offset=2000,
                      video_file=dict(name=up["name"], mimetype="video/mp4", s3key=up["s3key"])))
    done.append(n)
    _save("progulki_done.json", done)
    return {"status": "published", "episode": n, "left": 30 - len(done), **r}
