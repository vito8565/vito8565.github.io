"""Manual single image. No scheduler, Stories, state writes or publish retries."""
import hashlib
import io
import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image

ACCOUNT = "sukhumskiy_vestnik_"
TARGET = "29384741381191902"
RAW = "https://raw.githubusercontent.com/vito8565/vito8565.github.io/"
DEFAULT_VERSION = "v22.0"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, *, form=None, token=None, limit=2_000_000):
    headers = {"User-Agent": "Vestnik-one-post/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = urlencode(form).encode("utf-8") if form is not None else None
    req = Request(url, headers=headers, data=data)
    try:
        with build_opener(NoRedirect).open(req, timeout=25) as response:
            data = response.read(limit + 1)
    except (HTTPError, URLError, TimeoutError) as exc:
        status = getattr(exc, "code", type(exc).__name__)
        raise RuntimeError(f"HTTP-запрос не завершён: {status}. Не повторяйте публикацию вслепую.") from None
    if len(data) > limit:
        raise ValueError("Ответ превышает допустимый размер.")
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def approved_assets(commit, get=request):
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        raise ValueError("Нужен полный SHA коммита с одобренными материалами.")
    root = RAW + commit + "/sukhum-autopost/manual-post/"
    image_url = root + "post.jpg"
    image = get(image_url, limit=8_000_000)
    caption = get(root + "caption.txt", limit=12_000).decode("utf-8").strip()
    Image.MAX_IMAGE_PIXELS = 10_000_000
    with Image.open(io.BytesIO(image)) as pic:
        if pic.format != "JPEG" or pic.size != (1080, 1350) or pic.mode != "RGB":
            raise ValueError("Ожидается JPEG RGB размером 1080×1350.")
        pic.load()
    if len(caption) > 2200 or len(set(re.findall(r"https://[^\s]+", caption))) < 2:
        raise ValueError("Нужна подпись до 2200 знаков с двумя прямыми ссылками.")
    digest = sha((ACCOUNT + ":" + sha(image) + ":" + sha(caption.encode("utf-8"))).encode())
    return image_url, caption, digest


def meta_api(token, configured=None, get=request):
    host = configured or (
        f"https://graph.instagram.com/{DEFAULT_VERSION}"
        if token.startswith("IGAA") else f"https://graph.facebook.com/{DEFAULT_VERSION}"
    )
    if not re.fullmatch(r"https://graph\.(?:instagram|facebook)\.com/v\d+\.\d+", host):
        raise ValueError("Неизвестный адрес Meta API.")
    def api(path, params=None, form=None):
        query = "?" + urlencode(params) if params else ""
        obj = json.loads(get(host + "/" + path + query, form=form, token=token))
        if not isinstance(obj, dict) or "error" in obj:
            raise RuntimeError("Meta вернула ошибку. Живую отправку не повторять автоматически.")
        return obj
    return api


def publish_one(api, image_url, caption, sleep=time.sleep):
    acct = api(TARGET, {"fields": "id,username"})
    if str(acct.get("id")) != TARGET or acct.get("username", "").casefold() != ACCOUNT:
        raise RuntimeError("Аккаунт Meta не совпадает с аккаунтом Вестника.")
    recent = api(f"{TARGET}/media", {"fields": "id,caption", "limit": 30}).get("data")
    if not isinstance(recent, list):
        raise RuntimeError("Не удалось проверить недавние публикации.")
    if any(x.get("caption", "").strip() == caption for x in recent):
        raise RuntimeError("Пост с такой подписью уже есть; повтор заблокирован.")
    container = api(f"{TARGET}/media", form={"image_url": image_url, "caption": caption}).get("id", "")
    if not isinstance(container, str) or not container.isdigit():
        raise RuntimeError("Meta не вернула номер контейнера.")
    for _ in range(8):
        status = api(container, {"fields": "status_code"}).get("status_code")
        if status == "FINISHED":
            break
        if status != "IN_PROGRESS":
            raise RuntimeError("Meta не подготовила контейнер; отправка остановлена.")
        sleep(5)
    else:
        raise RuntimeError("Контейнер не готов; отправка остановлена.")
    media = api(f"{TARGET}/media_publish", form={"creation_id": container}).get("id")
    if not isinstance(media, str) or not media.isdigit():
        raise RuntimeError("Публикация не подтверждена. Проверьте ленту перед повтором.")
    details = api(media, {"fields": "id,permalink"})
    if str(details.get("id")) != media or not details.get("permalink"):
        raise RuntimeError("Meta вернула ID, но ссылка не подтверждена. Не запускайте повтор.")
    return details


def execute(mode, env, get=request, api=None):
    if mode not in ("preview", "publish"):
        raise ValueError("Только preview или publish.")
    if mode == "publish":
        if env.get("VESTNIK_ENABLE_MANUAL_PUBLISH") != "true":
            raise RuntimeError("Живая отправка не включена.")
        if env.get("GITHUB_REF") != "refs/heads/main" or env.get("GITHUB_RUN_ATTEMPT") != "1":
            raise RuntimeError("Живая отправка разрешена только из main, без повторов запуска.")
    image, caption, digest = approved_assets(env.get("VESTNIK_ASSET_COMMIT"), get)
    if mode == "preview":
        return {"status": "preview", "account": ACCOUNT, "digest": digest}
    if env.get("VESTNIK_APPROVED_DIGEST") != digest:
        raise RuntimeError("Контрольный код не совпадает с проверенными материалами.")
    if env.get("IG_USER_ID") not in (None, "", TARGET):
        raise RuntimeError("Настроен другой ID Instagram.")
    token = env.get("IG_ACCESS_TOKEN", "")
    if not token:
        raise RuntimeError("Секрет Instagram недоступен.")
    return publish_one(api or meta_api(token, env.get("IG_API_HOST"), get), image, caption)


if __name__ == "__main__":
    try:
        print(json.dumps(execute(sys.argv[1] if len(sys.argv) == 2 else "", os.environ), ensure_ascii=False))
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
