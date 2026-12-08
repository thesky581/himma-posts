"""One-off test of posts with sound (run by .github/workflows/sample.yml). Publishes NOTHING.

    python -m bot.sample build feed-001   -> media/feed-001/1.mp4 ...
    (the workflow then pushes media/ to the 'media' branch so Instagram can fetch it)
    python -m bot.sample check feed-001                                -> sends the videos to Telegram and asks
                                                                          Instagram to PREPARE them (not publish)
"""
import json
import os
import sys
from pathlib import Path

from bot.instagram import Instagram
from bot import media
from bot.telegram import Telegram

ROOT = Path(__file__).resolve().parent.parent


def item(item_id):
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    return next(i for i in manifest["feed"] if i["id"] == item_id)


def main():
    step, item_id = sys.argv[1], sys.argv[2]
    post = item(item_id)
    out = ROOT / "media" / item_id
    if step == "build":
        sound = json.loads((ROOT / "sounds.json").read_text(encoding="utf-8"))[item_id]
        pictures = [ROOT / p for p in post["pics"]]
        files = media.make_videos(pictures, media.slide_tracks(sound, len(pictures), ROOT / "media-work"), out)
        print("made", [f"{f.name} {f.stat().st_size // 1024} KB" for f in files])
        return
    tg = Telegram(os.environ["TG_TOKEN"], os.environ["TG_CHAT_ID"])
    files = sorted(out.glob("*.mp4"), key=lambda f: int(f.stem))
    tg.send_text(f"🎵 تجربة الصوت للمنشور {int(item_id.split('-')[1])}: كل شريحة فيديو ثابت يحمل الصوت. "
                 "هكذا ستبدو، ولم يُنشر شيء.")
    tg.send_album(files)
    repo, sha = os.environ["GITHUB_REPOSITORY"], os.environ["MEDIA_SHA"]
    urls = [f"https://raw.githubusercontent.com/{repo}/{sha}/{item_id}/{f.name}" for f in files]
    ig = Instagram(os.environ["IG_TOKEN"], os.environ["IG_USER_ID"])
    try:
        children = [ig._container(media_type="VIDEO", video_url=u, is_carousel_item="true") for u in urls]
        for c in children:
            ig._wait(c, seconds=300)
        parent = ig._container(media_type="CAROUSEL", children=",".join(children), caption="test")
        ig._wait(parent, seconds=300)
        result = "✅ إنستغرام قبل الفيديوهات وجهّز المنشور بالصوت (لم يُنشر). الطريقة تعمل."
    except Exception as e:  # noqa: BLE001
        result = f"⚠️ إنستغرام لم يقبلها: {e}"
    print(result)
    tg.send_text(result)


if __name__ == "__main__":
    main()
