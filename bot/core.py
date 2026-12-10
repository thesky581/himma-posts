"""The bot's decisions, with no network: what to preview, what the user's replies mean, what to publish.

tick() is called every ~15 minutes with the time and the new Telegram updates; it returns the new state
and a list of Actions for run.py to carry out. Nothing is ever published unless its slot is "approved".
"""
import copy
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MAX_CAPTION = 2200
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
KEEP_DAYS = 14


@dataclass
class Action:
    kind: str                      # send_preview | send_text | publish | answer_callback
    slot: str | None = None
    payload: dict = field(default_factory=dict)


def new_state() -> dict:
    return {"next_feed": 0, "next_story": 0, "tg_offset": 0, "paused": False,
            "awaiting_edit": None, "done_notified": [], "slots": {}}


def _clock(cfg, hhmm, day):
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=timezone(timedelta(hours=cfg["utc_offset"])))


def slot_time(cfg, slot):
    day, kind = slot.split(" ")[:2]  # manual days add a number: "2026-12-14 feed 2"
    return _clock(cfg, cfg["feed_time"] if kind == "feed" else cfg["story_time"], datetime.fromisoformat(day))


def _item(manifest, kind, item_id):
    return next(i for i in manifest["feed" if kind == "feed" else "stories"] if i["id"] == item_id)


def _caption(slot, item):
    """The owner's own text if they sent one, else the version they chose (2 = the humanized copy)."""
    if slot.get("caption") is not None:
        return slot["caption"]
    if slot.get("choice") == 2 and item.get("caption_h"):
        return item["caption_h"]
    return item.get("caption")


def _preview(cfg, manifest, key, slot, caption_only=False):
    kind = key.split(" ")[1]
    item = _item(manifest, kind, slot["item"])
    caption = slot["caption"] if slot.get("caption") is not None else item.get("caption")
    second = None if slot.get("caption") is not None else item.get("caption_h")
    when = slot_time(cfg, key)
    return Action("send_preview", key, {
        "kind": kind, "item": item, "caption": caption, "caption_h": second, "caption_only": caption_only,
        "can_approve": caption is None or len(caption) <= MAX_CAPTION,
        "when": f"{when:%Y-%m-%d} {when:%H:%M}"})


def _text(t):
    return Action("send_text", None, {"text": t})


def _status_text(state, manifest):
    f, s = state["next_feed"], state["next_story"]
    lines = ["⏸ النشر متوقف مؤقتًا (/resume للاستئناف)" if state["paused"] else "▶️ النشر يعمل",
             f"المنشور التالي: {f + 1} من {len(manifest['feed'])}",
             f"الستوري التالية: {s + 1} من {len(manifest['stories'])}"]
    waiting = [k for k, v in sorted(state["slots"].items()) if v["status"] in ("previewed", "approved")]
    lines += [f"{k}: {'✅ موافق عليه' if state['slots'][k]['status'] == 'approved' else 'بانتظار موافقتك'}" for k in waiting]
    return "\n".join(lines)


def _handle_callback(state, cb, manifest, actions):
    action, _, key = cb.get("data", "").partition("|")
    slot = state["slots"].get(key)

    def answer(t, clear=True):
        # Taps are read up to 15 minutes late, so run.py also removes the buttons and sends `t` as a message.
        actions.append(Action("answer_callback", key, {"id": cb["id"], "text": t, "clear": clear,
                                                       "message_id": cb.get("message", {}).get("message_id")}))

    if slot is None:
        return answer("هذا المنشور لم يعد موجودًا")
    kind = key.split(" ")[1]
    if slot["status"] == "uncertain":
        if action == "done":
            return _mark_posted(state, key, slot, "", answer)
        if action == "retry":
            slot["status"] = "approved"
            return answer("🔁 سأحاول النشر مرة أخرى الآن")
        return answer("أجب أولًا: هل ظهر على إنستغرام؟", clear=False)
    if slot["status"] == "posted":
        return answer("نُشر مسبقًا")
    if slot["status"] in ("missed", "skipped"):
        return answer("فات موعده؛ سيعود في المعاينة القادمة")
    if action in ("ok", "ok1", "ok2"):
        if action != "ok":
            slot["choice"] = int(action[-1])
        caption = _caption(slot, _item(manifest, kind, slot["item"]))
        if caption is not None and len(caption) > MAX_CAPTION:
            return answer(f"النص أطول من {MAX_CAPTION} حرفًا بـ {len(caption) - MAX_CAPTION}؛ اضغط ✏️ عدّل", clear=False)
        slot["status"] = "approved"
        which = "" if slot.get("caption") is not None or action == "ok" else f" بالنسخة {action[-1]}"
        answer(f"✅ تمت الموافقة على ({key}){which}، سيُنشر في موعده")
    elif action == "edit" and kind == "feed":
        state["awaiting_edit"] = key
        answer("✏️ انسخ إحدى النسختين، وعدّلها، ثم أرسلها هنا كاملة في رسالة واحدة، وسأعرضها عليك للموافقة.\n"
               "وفي المرات القادمة يكفي أن ترد (Reply) على رسالة المنشور بالنص الجديد، دون الضغط على عدّل.")
    elif action == "skip":
        slot["status"] = "skipped"
        answer(f"⏭ أُجّل ({key})؛ سيعود في المعاينة القادمة")


def _mark_posted(state, key, slot, link, answer=None):
    kind = key.split(" ")[1]
    slot["status"] = "posted"
    slot["link"] = link
    number = int(slot["item"].split("-")[1])
    state[f"next_{kind}"] = max(state[f"next_{kind}"], number)  # ids are numbered 1.. in list order
    if answer:
        answer(f"تمام، سُجّل ({key}) منشورًا")


def _handle_message(state, msg, cfg, manifest, actions):
    t = (msg.get("text") or "").strip()
    if t == "/pause":
        state["paused"] = True
        actions.append(_text("⏸ أوقفت النشر والمعاينات. أرسل /resume للاستئناف."))
    elif t == "/resume":
        state["paused"] = False
        actions.append(_text("▶️ استُؤنف النشر."))
    elif t in ("/status", "/start"):
        actions.append(_text(_status_text(state, manifest)))
    elif t and (_replied_key(msg) or state["awaiting_edit"]):
        key = _replied_key(msg) or state["awaiting_edit"]
        state["awaiting_edit"] = None
        slot = state["slots"].get(key)
        if slot and slot["status"] in ("previewed", "approved"):
            slot["caption"] = t
            slot["status"] = "previewed"
            actions.append(_preview(cfg, manifest, key, slot, caption_only=True))


def _replied_key(msg):
    """A reply to a preview message edits that post: its text ends with the post's key, e.g. (2026-12-14 feed)."""
    m = re.search(r"\d{4}-\d{2}-\d{2} feed", (msg.get("reply_to_message") or {}).get("text") or "")
    return m.group(0) if m else None


def tick(state: dict, now: datetime, updates: list, manifest: dict, cfg: dict):
    state = copy.deepcopy(state)
    actions = []
    now = now.astimezone(timezone(timedelta(hours=cfg["utc_offset"])))
    window = timedelta(hours=cfg["window_hours"])

    for u in updates:
        state["tg_offset"] = max(state["tg_offset"], u["update_id"] + 1)
        cb, msg = u.get("callback_query"), u.get("message")
        chat = (cb or {}).get("message", {}).get("chat", {}).get("id") if cb else (msg or {}).get("chat", {}).get("id")
        if str(chat) != str(cfg["chat_id"]):
            continue
        if cb:
            _handle_callback(state, cb, manifest, actions)
        elif msg:
            _handle_message(state, msg, cfg, manifest, actions)

    if not state["paused"]:
        today = now.date()
        if now >= _clock(cfg, cfg["preview"], today):
            ended = []
            if cfg.get("manual"):  # the owner posts by hand: send the whole day's posts at once, ready to post
                _hand_over_day(state, manifest, cfg, today, actions, ended)
                due = []
            else:
                due = [(f"{today} feed", "feed")]
            tomorrow = today + timedelta(days=1)
            if DAY_NAMES[tomorrow.weekday()] in cfg["story_days"]:
                due.append((f"{tomorrow} story", "story"))
            for key, kind in due:
                items = manifest["feed" if kind == "feed" else "stories"]
                index = state[f"next_{kind}"]
                if key in state["slots"] or now >= slot_time(cfg, key) + window:
                    continue
                if index >= len(items):
                    if kind not in state["done_notified"]:
                        state["done_notified"].append(kind)
                        ended.append("المنشورات" if kind == "feed" else "الستوريات")
                    continue
                state["slots"][key] = {"item": items[index]["id"], "status": "previewed", "caption": None,
                                       "reminded": False, "errors": 0, "version": items[index].get("version"),
                                       "frames_done": state.setdefault("carry_frames", {}).pop(items[index]["id"], 0)}
                actions.append(_preview(cfg, manifest, key, state["slots"][key]))
            if ended:
                actions.append(_text(f"🏁 انتهت {' و'.join(ended)} الجاهزة. أخبر Claude ليجهّز المزيد."))

    for key, slot in sorted(state["slots"].items()):
        kind = key.split(" ")[1]
        if slot["status"] == "previewed" and slot.get("caption") is None:
            item = _item(manifest, kind, slot["item"])
            if item.get("version") != slot.get("version"):  # changed while waiting: show the new one
                slot["version"] = item.get("version")
                actions.append(_text(f"🔄 حدّثتُ ({key})، فهذه معاينته الجديدة."))
                actions.append(_preview(cfg, manifest, key, slot))
                continue
        if slot["status"] == "publishing":  # an earlier run stopped in the middle of publishing
            actions.append(_uncertain(key, slot, "توقف النشر في منتصفه"))
            continue
        start = slot_time(cfg, key)
        if slot["status"] not in ("previewed", "approved") or now < start:
            continue
        kind = key.split(" ")[1]
        item = _item(manifest, kind, slot["item"])
        if now >= start + window:
            slot["status"] = "missed"
            if kind == "story" and slot["frames_done"]:
                state.setdefault("carry_frames", {})[slot["item"]] = slot["frames_done"]
            actions.append(_text(f"⌛ لم يُنشر ({key}) لأن موعده فات دون موافقة أو تعذّر نشره. سيعود في المعاينة القادمة."))
        elif slot["status"] == "approved" and item.get("version") != slot.get("version"):
            slot["status"], slot["version"] = "previewed", item.get("version")  # changed since the owner saw it
            actions.append(_text(f"🔄 تغيّر ({key}) بعد موافقتك، فهذه نسخته الجديدة. وافق عليها من جديد."))
            actions.append(_preview(cfg, manifest, key, slot))
        elif slot["status"] == "approved" and not state["paused"]:
            actions.append(Action("publish", key, {"kind": kind, "item": item, "caption": _caption(slot, item),
                                                   "start_frame": slot["frames_done"]}))
        elif slot["status"] == "previewed" and not slot["reminded"]:
            slot["reminded"] = True
            actions.append(_text(f"⏰ حان موعد ({key}) ولم توافق عليه بعد. إن وافقت خلال {cfg['window_hours']} ساعات نُشر فورًا."))

    oldest = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
    state["slots"] = {k: v for k, v in state["slots"].items() if k[:10] >= oldest}
    return state, actions


def _hand_over_day(state, manifest, cfg, today, actions, ended):
    """Manual mode: one slot per posting time ("<day> feed", "<day> feed 2", ...), all sent at preview time.
    They count as posted once sent: the owner posts them by hand at the times given."""
    if f"{today} feed" in state["slots"]:
        return
    items = manifest["feed"]
    times = cfg.get("post_times") or [cfg["feed_time"]]
    for n, hhmm in enumerate(times, 1):
        index = state["next_feed"]
        if index >= len(items):
            if "feed" not in state["done_notified"]:
                state["done_notified"].append("feed")
                ended.append("المنشورات")
            return
        item, key = items[index], f"{today} feed" + ("" if n == 1 else f" {n}")
        state["slots"][key] = {"item": item["id"], "status": "posted", "caption": None, "reminded": False,
                               "errors": 0, "version": item.get("version"), "frames_done": 0, "handed": True}
        state["next_feed"] = index + 1
        actions.append(Action("hand_over", key, {"item": item, "caption": item.get("caption"),
                                                 "caption_h": item.get("caption_h"), "time": hhmm}))


def _uncertain(key, slot, why):
    slot["status"] = "uncertain"
    return Action("send_text", key, {
        "text": f"❓ لا أعرف إن كان ({key}) قد نُشر ({why}). افتح إنستغرام وتأكّد، ثم أخبرني. لن أنشره من جديد قبل جوابك.",
        "buttons": [("✅ نعم، ظهر", f"done|{key}"), ("🔁 لا، أعد المحاولة", f"retry|{key}")]})


def apply_publish_result(state: dict, key: str, ok: bool, info: str, frames_done: int | None = None,
                         uncertain: bool = False, dry: bool = False):
    """uncertain: Instagram may have published (the final call failed), so never retry by itself.
    dry: practice run; the slot is closed but the list does not move on."""
    state = copy.deepcopy(state)
    slot = state["slots"][key]
    kind = key.split(" ")[1]
    if frames_done is not None:
        slot["frames_done"] = frames_done
    if uncertain:
        return state, [_uncertain(key, slot, info)]
    if ok and dry:
        slot["status"] = "posted"
        return state, [_text(f"(تجربة) هنا كان سيُنشر ({key}). لم يُنشر شيء فعلًا.")]
    if ok:
        _mark_posted(state, key, slot, info)
        number = int(slot["item"].split("-")[1])
        if kind == "feed":
            return state, [_text(f"✅ تم نشر المنشور {number}\n{info}")]
        return state, [_text(f"✅ نُشرت الستوري {number}. أضفها إلى الـHighlight «حديث» من التطبيق.")]
    slot["errors"] = slot.get("errors", 0) + 1
    if slot["errors"] > 1:  # told once; the "missed" message follows if it never works
        return state, []
    return state, [_text(f"⚠️ تعذّر النشر ({key}): {info}\nسأحاول مرة أخرى بعد ربع ساعة.")]
