"""One run of the bot (GitHub runs it every 15 minutes).

Environment: TG_TOKEN, TG_CHAT_ID, IG_TOKEN, IG_USER_ID (GitHub Secrets).
  DRY_RUN=1   do everything except publish on Instagram (practice; the lists do not move on)
  OFFLINE=1   no network at all; print what would be done (for testing on a computer)
  FAKE_NOW    ISO time to pretend it is, e.g. 2026-12-14T21:05+04:00 (only with OFFLINE)
  --whoami    print the chat ids that wrote to the bot (to find TG_CHAT_ID), then stop
"""
import json
import os
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from bot import core, media
from bot.instagram import Instagram, PublishUncertain
from bot.telegram import Telegram

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("STATE_FILE") or ROOT / "state.json")


class Printer:
    """Stands in for Telegram and Instagram when OFFLINE=1."""
    def get_updates(self, offset):
        return json.loads(os.environ.get("FAKE_UPDATES", "[]"))

    def __getattr__(self, name):
        def show(*args, **kwargs):
            print(f"[{name}]", *args, kwargs or "")
            return "offline"
        return show


def picture_urls(cfg, item, start=0):
    tag = f"?v={item['version'][:10]}" if item.get("version") else ""  # a fixed picture gets a new link
    return [f"https://raw.githubusercontent.com/{cfg['repo']}/{cfg['branch']}/{p}{tag}" for p in item["pics"]][start:]


def fetch_updates(tg, offset):
    try:
        return tg.get_updates(offset)
    except Exception:  # noqa: BLE001 - Telegram down must not stop approved posts from going out
        traceback.print_exc()
        return []


def save(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def push_state():
    """Commit and push state.json now. True if it reached GitHub (always True off GitHub)."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return True
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).returncode == 0  # noqa: E731
    git("add", "state.json")
    git("commit", "-m", "bot state (publishing)")
    for _ in range(3):
        if git("pull", "--rebase", "origin", "main") and git("push", "origin", "HEAD:main"):
            return True
    return False


def sound_videos(cfg, item, online=False):
    """The post's pictures as still videos with its recitation. online: also put them on the 'media'
    branch and return Instagram-readable links."""
    media.ensure_ffmpeg()
    pictures = [ROOT / p for p in item["pics"]]
    tracks = media.slide_tracks(item["sound"], len(pictures), ROOT / "media-work" / item["id"])
    folder = ROOT / "media"
    subprocess.run(["rm", "-rf", str(folder)], check=False)
    files = media.make_videos(pictures, tracks, folder / item["id"])
    if not online:
        return files, []
    sha = media.push_media(folder, cfg["repo"], os.environ["GITHUB_TOKEN"])
    raw = f"https://raw.githubusercontent.com/{cfg['repo']}/{sha}/{item['id']}"
    return files, [f"{raw}/{f.name}" for f in files]


def preview(tg, cfg, a):
    p, item = a.payload, a.payload["item"]
    number = int(item["id"].split("-")[1])
    if not p["caption_only"]:
        album = [ROOT / p for p in item["pics"]]
        if item.get("sound") and not cfg.get("manual"):
            try:
                album = sound_videos(cfg, item)[0]
                tg.send_text(f"🎧 الصوت: {item['sound']['label']} (اضغط على الفيديو لتسمعه)")
            except Exception as e:  # noqa: BLE001 - still show the pictures; publishing will try again
                tg.send_text(f"⚠️ لم أستطع تجهيز التلاوة للمعاينة: {e}")
        tg.send_album(album)
    tag = f"({a.slot})"  # replying to a message with this tag edits the post
    if p["kind"] == "feed" and p.get("caption_h"):
        head = f"📅 منشور {p['when']} — رقم {number}: {item['title']}"
        tg.send_text(f"{head}\n\n1️⃣ النسخة ١ (الأصلية):\n\n{p['caption']}\n\n{tag}")
        second = p["caption_h"]
        buttons = [[("✅ انشر النسخة ١", f"ok1|{a.slot}"), ("✅ انشر النسخة ٢", f"ok2|{a.slot}")],
                   [("✏️ عدّل", f"edit|{a.slot}"), ("⏭ أجّل", f"skip|{a.slot}")]]
        if max(len(second), len(p["caption"])) > core.MAX_CAPTION:
            second += f"\n\n⚠️ إحدى النسختين أطول من {core.MAX_CAPTION} حرفًا، فلن تُقبل. اضغط ✏️ عدّل وأرسل نصًا أقصر."
        tg.send_text(f"2️⃣ النسخة ٢ (المحسّنة):\n\n{second}\n\n"
                     f"اختر نسخة، أو رُدّ (Reply) على أي من الرسالتين بنصك المعدّل. {tag}", buttons=buttons)
        return
    if p["kind"] == "feed":
        head = f"📅 منشور {p['when']} — رقم {number}: {item['title']}"
        body = p["caption"]
        buttons = [("✅ انشر", f"ok|{a.slot}"), ("✏️ عدّل", f"edit|{a.slot}"), ("⏭ أجّل", f"skip|{a.slot}")]
    else:
        head = f"📱 ستوري {p['when']} — رقم {number}: {item['title']}"
        body = f"({len(item['pics'])} صور، تُنشر بالترتيب. راجع الحديث في الصور أعلاه.)"
        buttons = [("✅ انشر", f"ok|{a.slot}"), ("⏭ أجّل", f"skip|{a.slot}")]
    if not p["can_approve"]:
        body += f"\n\n⚠️ النص {len(p['caption'])} حرفًا، والحد {core.MAX_CAPTION}. اضغط ✏️ عدّل وأرسل نصًا أقصر."
        buttons = buttons[1:]
    tg.send_text(f"{head}\n\n{body}\n\n{tag}", buttons=buttons)


def hand_over(tg, a, state):
    """Manual mode: the owner adds Instagram music by hand, so send the ready post instead of publishing it."""
    send_ready(tg, a.payload["item"], a.payload["caption"])
    state = json.loads(json.dumps(state))
    core._mark_posted(state, a.slot, state["slots"][a.slot], "")
    return state, []


def at(hhmm):
    """19:00 -> الساعة 7:00 مساءً"""
    h, m = map(int, hhmm.split(":"))
    return f"الساعة {h % 12 or 12}:{m:02d} {'مساءً' if h >= 12 else 'صباحًا'}"


def send_day_post(tg, a):
    """Manual mode, sent at preview time: the video, both caption versions, then when to post it."""
    p, item = a.payload, a.payload["item"]
    number = int(item["id"].split("-")[1])
    files = video_or_picture(item)
    tg.send_album(files)
    tg.send_text(f"1️⃣ النسخة ١ (الأصلية):\n\n{p['caption']}")
    if p.get("caption_h"):
        tg.send_text(f"2️⃣ النسخة ٢ (المحسّنة):\n\n{p['caption_h']}")
    tip = f"\n🎵 صوت مقترح: ابحث في موسيقى إنستغرام عن «{item['sound']['label'].split('،')[0]}»" if item.get("sound") else ""
    tg.send_text(f"📲 المنشور {number} «{item['title']}»: انشره {at(p['time'])}.\n"
                 f"احفظ {'الفيديو' if files[0].suffix == '.mp4' else 'الصورة'}، وانسخ إحدى النسختين، ثم انشره Reel (➕ ثم Reel) وأضف الصوت.{tip}")


def video_or_picture(item):
    files = [ROOT / x for x in item["pics"]]
    if os.environ.get("GITHUB_ACTIONS"):  # on GitHub: send the hook as a video, so music can be added to the Reel
        try:
            media.ensure_ffmpeg()
            (ROOT / "media").mkdir(exist_ok=True)
            return [media.still_video(files[0], ROOT / "media" / f"{item['id']}.mp4")]
        except Exception:  # noqa: BLE001  the picture still works
            traceback.print_exc()
    return files


def send_ready(tg, item, caption):
    number = int(item["id"].split("-")[1])
    files = video_or_picture(item)
    what = "الفيديو" if files[0].suffix == ".mp4" else "الصورة"
    tg.send_album(files)
    tg.send_text(caption)
    tip = f"\n🎵 صوت مقترح: ابحث في موسيقى إنستغرام عن «{item['sound']['label'].split('،')[0]}»" if item.get("sound") else ""
    tg.send_text(f"📲 حان وقت المنشور {number}: احفظ {what}، وانسخ النص الذي فوق هذه الرسالة، ثم انشره Reel من إنستغرام (➕ ثم Reel)، وأضف الصوت.{tip}")


def publish(ig, tg, cfg, a, state, dry, push=push_state, save=save):
    p, item = a.payload, a.payload["item"]
    if p["kind"] == "feed" and cfg.get("manual"):
        return hand_over(tg, a, state)
    if dry:
        return core.apply_publish_result(state, a.slot, True, "", len(item["pics"]), dry=True)
    slot = state["slots"][a.slot]
    slot["status"] = "publishing"  # if this run dies from here on, the next run asks instead of posting again
    save(state)
    if not push():
        slot["status"] = "approved"  # could not record it, so do not publish now; next run tries again
        save(state)
        return state, []
    if p["kind"] == "feed":
        try:
            if item.get("sound"):
                link = ig.publish_feed_videos(sound_videos(cfg, item, online=True)[1], p["caption"])
            else:
                link = ig.publish_feed(picture_urls(cfg, item), p["caption"])
        except PublishUncertain as e:
            return core.apply_publish_result(state, a.slot, False, str(e), uncertain=True)
        except Exception as e:  # noqa: BLE001 - nothing went out; reported, retried next run
            slot["status"] = "approved"
            return core.apply_publish_result(state, a.slot, False, str(e))
        return core.apply_publish_result(state, a.slot, True, link)
    done = p["start_frame"]
    try:
        for url in picture_urls(cfg, item, done):
            ig.publish_story(url)
            done += 1
            slot["frames_done"] = done
            save(state)
    except PublishUncertain as e:
        return core.apply_publish_result(state, a.slot, False, str(e), done, uncertain=True)
    except Exception as e:  # noqa: BLE001
        slot["status"] = "approved"
        return core.apply_publish_result(state, a.slot, False, str(e), done)
    return core.apply_publish_result(state, a.slot, True, "", done)


def send(tg, action):
    tg.send_text(action.payload["text"], buttons=action.payload.get("buttons"))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = json.loads((ROOT / "bot" / "config.json").read_text(encoding="utf-8"))
    cfg["chat_id"] = os.environ.get("TG_CHAT_ID", "")
    cfg["repo"] = os.environ.get("GITHUB_REPOSITORY") or cfg["repo"]
    offline = os.environ.get("OFFLINE") == "1"
    dry = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")
    if offline:
        tg = ig = Printer()
    else:
        tg = Telegram(os.environ["TG_TOKEN"], cfg["chat_id"])
        ig = Instagram(os.environ.get("IG_TOKEN", ""), os.environ.get("IG_USER_ID", ""))
    if "--whoami" in sys.argv:  # setup check: also confirm the Instagram key works (reads only)
        try:
            print("instagram account:", ig._call(ig.user_id, fields="username,name").get("username"))
        except Exception as e:  # noqa: BLE001
            print("instagram check failed:", e)
        for u in tg.get_updates(0):
            chat = (u.get("message") or {}).get("chat", {})
            print("chat id:", chat.get("id"), chat.get("first_name", ""))
        return
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    sounds = json.loads((ROOT / "sounds.json").read_text(encoding="utf-8")) if (ROOT / "sounds.json").exists() else {}
    for entry in manifest["feed"]:
        entry["sound"] = sounds.get(entry["id"])  # the recitation that goes with the post, if any
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else core.new_state()
    if "--send" in sys.argv:  # try-out: send a ready post now (version 1 caption); changes nothing
        item = next(i for i in manifest["feed"] if i["id"] == sys.argv[sys.argv.index("--send") + 1])
        send_ready(tg, item, item["caption"])
        return
    now = datetime.fromisoformat(os.environ["FAKE_NOW"]) if offline and os.environ.get("FAKE_NOW") else datetime.now(timezone.utc)

    state, actions = core.tick(state, now, fetch_updates(tg, state["tg_offset"]), manifest, cfg)
    save(state)
    for a in actions:
        try:
            if a.kind == "send_preview":
                try:
                    preview(tg, cfg, a)
                except Exception as e:
                    if not a.payload["caption_only"]:
                        state["slots"].pop(a.slot, None)  # never shown, so try again next run
                    try:
                        tg.send_text(f"⚠️ تعذّر إرسال معاينة ({a.slot}): {e}\nسأحاول مرة أخرى في الدورة القادمة.")
                    except Exception:  # noqa: BLE001
                        pass
                    raise
            elif a.kind == "send_text":
                send(tg, a)
            elif a.kind == "hand_over":
                try:
                    send_day_post(tg, a)
                except Exception as e:
                    try:
                        tg.send_text(f"⚠️ تعذّر إرسال ({a.slot}): {e}\nأخبر Claude ليرسله لك.")
                    except Exception:  # noqa: BLE001
                        pass
                    raise
            elif a.kind == "answer_callback":
                p = a.payload
                for step in (lambda: tg.answer_callback(p["id"], p["text"][:190]),
                             lambda: p["clear"] and p["message_id"] and tg.remove_buttons(p["message_id"]),
                             lambda: tg.send_text(p["text"])):
                    try:
                        step()
                    except Exception:  # noqa: BLE001 - an old tap can no longer be answered; the message still goes
                        traceback.print_exc()
            elif a.kind == "publish":
                state, more = publish(ig, tg, cfg, a, state, dry)
                for m in more:
                    send(tg, m)
        except Exception:  # noqa: BLE001 - one failed message must not stop the rest
            traceback.print_exc()
        save(state)


if __name__ == "__main__":
    main()
