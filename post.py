"""Hiketing daily Instagram autopost (free stack).
Usage:
  python post.py generate   -> picks trend, writes posts/<date>.png + posts/<date>.json
  python post.py publish    -> posts that image to Instagram via Graph API
"""
import json, os, sys, time, datetime, textwrap
import xml.etree.ElementTree as ET
import requests
from PIL import Image, ImageDraw, ImageFont

TODAY = os.environ.get("POST_DATE") or datetime.date.today().isoformat()
IMG_PATH = f"posts/{TODAY}.png"
META_PATH = f"posts/{TODAY}.json"

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
IG_USER_ID = os.environ.get("IG_USER_ID", "")
IG_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"

BRAND = "hiketing.in"
BG, FG, ACCENT = (15, 23, 42), (255, 255, 255), (250, 204, 21)
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def get_trends():
    r = requests.get("https://trends.google.com/trending/rss?geo=IN", timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    return [i.findtext("title") for i in root.iter("item")][:20]


def gen_content(trends):
    prompt = f"""You run social media for Hiketing, a digital marketing agency (Meta ads, SEO, GMB, Instagram) in India.
Today's trending searches in India: {trends}
Pick ONE trend that can be tied to a useful digital marketing / business lesson (skip politics, tragedy, gambling, adult topics).
If none fits, make an evergreen digital marketing tip instead.
Return ONLY JSON with keys:
headline (max 8 words, English), subtext (max 18 words, English),
caption (Hinglish, 60-100 words, hook first line, ends with a CTA to DM or visit hiketing.in),
hashtags (list of 8-10 real, commonly used, correctly spelled hashtags, without #)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    for attempt in range(3):  # new models can be slow; retry on timeout / server busy
        try:
            r = requests.post(url, json=body, timeout=180)
            if r.status_code in (429, 500, 503) and attempt < 2:
                time.sleep(20)
                continue
            break
        except requests.exceptions.Timeout:
            if attempt == 2:
                raise
            time.sleep(10)
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def make_image(headline, subtext):
    img = Image.new("RGB", (1080, 1080), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([60, 60, 200, 72], fill=ACCENT)
    f_h, f_s, f_b = ImageFont.truetype(BOLD, 84), ImageFont.truetype(REG, 40), ImageFont.truetype(BOLD, 36)
    y = 220
    for line in textwrap.wrap(headline, 18):
        d.text((60, y), line, font=f_h, fill=FG)
        y += 105
    y += 30
    for line in textwrap.wrap(subtext, 38):
        d.text((60, y), line, font=f_s, fill=(203, 213, 225))
        y += 54
    d.text((60, 980), BRAND, font=f_b, fill=ACCENT)
    img.save(IMG_PATH)


def notify(msg):
    if TG_TOKEN and TG_CHAT:
        requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                      json={"chat_id": TG_CHAT, "text": msg}, timeout=30)


def generate():
    os.makedirs("posts", exist_ok=True)
    c = gen_content(get_trends())
    make_image(c["headline"], c["subtext"])
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in c["hashtags"])
    c["full_caption"] = f"{c['caption']}\n\n{tags}"
    json.dump(c, open(META_PATH, "w"), ensure_ascii=False, indent=2)
    print("Generated:", c["headline"])
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(f"## Today's post ({TODAY})\n\n**{c['headline']}**\n\n"
                    f"Image: posts/{TODAY}.png in the repo\n\n"
                    f"```\n{c['full_caption']}\n```\n\n"
                    "Approve the 'publish' job to post this on Instagram.\n")


def publish():
    c = json.load(open(META_PATH))
    if DRY_RUN:
        notify(f"[DRY RUN] {c['headline']}\n\n{c['full_caption']}")
        print("DRY RUN - not posting")
        return
    image_url = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{IMG_PATH}"
    base = f"https://graph.facebook.com/v21.0/{IG_USER_ID}"
    r = requests.post(f"{base}/media", data={"image_url": image_url,
                      "caption": c["full_caption"], "access_token": IG_TOKEN}, timeout=60)
    r.raise_for_status()
    cid = r.json()["id"]
    for _ in range(10):  # wait until container is ready
        s = requests.get(f"https://graph.facebook.com/v21.0/{cid}",
                         params={"fields": "status_code", "access_token": IG_TOKEN}, timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        time.sleep(5)
    p = requests.post(f"{base}/media_publish", data={"creation_id": cid, "access_token": IG_TOKEN}, timeout=60)
    p.raise_for_status()
    notify(f"Posted: {c['headline']}")
    print("Published", p.json())


if __name__ == "__main__":
    {"generate": generate, "publish": publish}[sys.argv[1]]()
