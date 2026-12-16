"""1080x1920 Stories and Reels. The entire source frame starts below the forecast."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FILTER = (
    "[0:v]split=2[back][front];"
    "[back]scale=270:480,boxblur=16:2,scale=1080:1920,setsar=1[bg];"
    "[front]scale=810:1440:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[subject];"
    "[bg][subject]overlay=(W-w)/2:480+(1440-h)/2[scene];"
    "[scene][1:v]overlay=0:0[v]"
)


def banner(tomorrow, date_line, temperature, details, path):
    panel = Image.new("RGB", (1080, 480), "#102c37")
    draw = ImageDraw.Draw(panel)
    font_path = str(Path(__file__).parent / "fonts" / "Montserrat.ttf")
    gold = "#f4cd89"

    def line(y, value, size, color, weight, height):
        while size > 0:
            f = ImageFont.truetype(font_path, size)
            try:
                f.set_variation_by_name(weight)
            except (OSError, ValueError, AttributeError):
                pass
            l, t, r, b = draw.textbbox((0, 0), value, font=f)
            if r - l <= 910 and b - t <= height:
                draw.text((540 - (l+r)/2, y - (t+b)/2), value, font=f, fill=color)
                return
            size -= 2
        raise ValueError("Forecast text too long")

    day = "ЗАВТРА" if tomorrow else "СЕГОДНЯ"
    line(181, f"{day}   •   {date_line}", 36, gold, "SemiBold", 48)
    line(296, temperature, 128, "#fffaf0", "ExtraBold", 134)
    line(411, details, 40, "#ffffff", "Medium", 60)
    draw.rectangle((0, 474, 1079, 479), fill=gold)
    panel.save(path)
    return path
