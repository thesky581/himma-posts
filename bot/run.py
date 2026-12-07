"""One run of the bot (GitHub runs it every 15 minutes).

Environment: TG_TOKEN, TG_CHAT_ID, IG_TOKEN, IG_USER_ID (GitHub Secrets).
  DRY_RUN=1   do everything except publish on Instagram (sends "(تجربة)" instead)
  OFFLINE=1   no network at all; print what would be done (for testing on a computer)
  FAKE_NOW    ISO time to pretend it is, e.g. 2026-12-14T21:05+04:00 (only with OFFLINE)
  --whoami    print the chat ids that wrote to the bot (to find TG_CHAT_ID), then stop
"""
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from bot import core
from bot.instagram import Instagram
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
    return [f"https://raw.githubusercontent.com/{cfg['repo']}/{cfg['branch']}/{p}" for p in item["pics"]][start:]


def preview(tg, cfg, a, state):
    p, item = a.payload, a.payload["item"]
    number = int(item["id"].split("-")[1])
    if not p["caption_only"]:
        tg.send_album(picture_urls(cfg, item))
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
    tg.send_text(f"{head}\n\n{body}", buttons=buttons)


def publish(ig, tg, cfg, a, state, dry):
    p, item = a.payload, a.payload["item"]
    if dry:
        tg.send_text(f"(تجربة) كان سيُنشر الآن: {a.slot} — {item['title']}")
        return core.apply_publish_result(state, a.slot, True, "(تجربة — لم يُنشر فعلًا)", len(item["pics"]))
    if p["kind"] == "feed":
        try:
            link = ig.publish_feed(picture_urls(cfg, item), p["caption"])
        except Exception as e:  # noqa: BLE001 - reported to the user, retried next run
            return core.apply_publish_result(state, a.slot, False, str(e))
        return core.apply_publish_result(state, a.slot, True, link)
    done = p["start_frame"]
    try:
        for url in picture_urls(cfg, item, done):
            ig.publish_story(url)
            done += 1
            state["slots"][a.slot]["frames_done"] = done
            save(state)  # a frame that is up is never posted twice
    except Exception as e:  # noqa: BLE001
        return core.apply_publish_result(state, a.slot, False, str(e), done)
    return core.apply_publish_result(state, a.slot, True, "", done)


def save(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = json.loads((ROOT / "bot" / "config.json").read_text(encoding="utf-8"))
    cfg["chat_id"] = os.environ.get("TG_CHAT_ID", "")
    offline, dry = os.environ.get("OFFLINE") == "1", os.environ.get("DRY_RUN") == "1"
    if offline:
        tg = ig = Printer()
    else:
        tg = Telegram(os.environ["TG_TOKEN"], cfg["chat_id"])
        ig = Instagram(os.environ.get("IG_TOKEN", ""), os.environ.get("IG_USER_ID", ""))
    if "--whoami" in sys.argv:
        for u in tg.get_updates(0):
            chat = (u.get("message") or {}).get("chat", {})
            print("chat id:", chat.get("id"), chat.get("first_name", ""))
        return
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else core.new_state()
    now = datetime.fromisoformat(os.environ["FAKE_NOW"]) if offline and os.environ.get("FAKE_NOW") else datetime.now(timezone.utc)

    state, actions = core.tick(state, now, tg.get_updates(state["tg_offset"]), manifest, cfg)
    save(state)
    for a in actions:
        try:
            if a.kind == "send_preview":
                try:
                    preview(tg, cfg, a, state)
                except Exception:
                    if not a.payload["caption_only"]:
                        state["slots"].pop(a.slot, None)  # never shown, so try again next run
                    raise
            elif a.kind == "send_text":
                tg.send_text(a.payload["text"])
            elif a.kind == "answer_callback":
                tg.answer_callback(a.payload["id"], a.payload["text"])
            elif a.kind == "publish":
                state, more = publish(ig, tg, cfg, a, state, dry)
                for m in more:
                    tg.send_text(m.payload["text"])
        except Exception:  # noqa: BLE001 - one failed message must not stop the rest
            traceback.print_exc()
        save(state)


if __name__ == "__main__":
    main()
