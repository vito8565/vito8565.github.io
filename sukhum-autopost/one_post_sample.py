"""Synthetic, offline validation. Genuine drafts and credentials are never used."""
from io import BytesIO
from pathlib import Path
import json

from PIL import Image, ImageDraw, ImageFont

from one_post import RAW, execute

commit = "0" * 40
root = RAW + commit + "/sukhum-autopost/manual-post/"
caption = "Synthetic sample. Do not publish.\nWeather reference: https://open-meteo.com/\nNews reference: https://apsnypress.apsnet.su/ru/"
image = Image.new("RGB", (1080, 1350), "#e9d5ae")
d = ImageDraw.Draw(image)
d.rectangle((60, 60, 1019, 1289), outline="#594233", width=3)
d.text((100, 170), "VESTNIK", fill="#30231a", font=ImageFont.load_default(size=92))
d.line((100, 305, 980, 305), fill="#594233", width=4)
d.text((100, 460), "SAMPLE ONLY", fill="#793e2c", font=ImageFont.load_default(size=86))
d.text((100, 605), "NOT A FORECAST", fill="#30231a", font=ImageFont.load_default(size=56))
d.text((100, 700), "NOT FOR PUBLICATION", fill="#30231a", font=ImageFont.load_default(size=50))
d.text((100, 1130), "Preview validation / No Meta requests", fill="#594233", font=ImageFont.load_default(size=37))
bytes_image = BytesIO()
image.save(bytes_image, format="JPEG", quality=90)
assets = {root + "post.jpg": bytes_image.getvalue(), root + "caption.txt": caption.encode()}
seen = []

def offline(url, **kwargs):
    if url not in assets:
        raise RuntimeError("Unexpected request in offline sample.")
    seen.append(url)
    return assets[url]

def no_meta(*args, **kwargs):
    raise RuntimeError("Preview attempted to call Meta.")

result = execute("preview", {"VESTNIK_ASSET_COMMIT": commit}, get=offline, api=no_meta)
if result["status"] != "preview" or len(seen) != 2:
    raise RuntimeError("Expected one JPEG and one caption.")
out = Path("single-post-sample")
out.mkdir(exist_ok=True)
(out / "sample.jpg").write_bytes(bytes_image.getvalue())
(out / "caption.txt").write_text(caption + "\n", encoding="utf-8")
(out / "report.json").write_text(json.dumps({"sample": True, "published": False, "meta_requests": 0, **result}, indent=2)+"\n", encoding="utf-8")
print("Sample JPEG and caption valid. Zero requests to Meta.")
