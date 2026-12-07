"""The few Telegram Bot API calls the bot needs."""
import json
import urllib.error
import urllib.request


class Telegram:
    def __init__(self, token, chat_id, opener=urllib.request.urlopen):
        self.base, self.chat_id, self.opener = f"https://api.telegram.org/bot{token}/", str(chat_id), opener

    def call(self, method, **params):
        req = urllib.request.Request(self.base + method, data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self.opener(req, timeout=60) as reply:
                data = json.loads(reply.read())
        except urllib.error.HTTPError as e:
            data = json.loads(e.read() or b"{}")
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('description')}")
        return data["result"]

    def get_updates(self, offset):
        return self.call("getUpdates", offset=offset, timeout=0, allowed_updates=["message", "callback_query"])

    def send_album(self, urls):
        if len(urls) == 1:
            self.call("sendPhoto", chat_id=self.chat_id, photo=urls[0])
        else:
            self.call("sendMediaGroup", chat_id=self.chat_id, media=[{"type": "photo", "media": u} for u in urls[:10]])

    def send_text(self, text, buttons=None):
        params = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            params["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
        return self.call("sendMessage", **params).get("message_id")

    def remove_buttons(self, message_id):
        self.call("editMessageReplyMarkup", chat_id=self.chat_id, message_id=message_id,
                  reply_markup={"inline_keyboard": []})

    def answer_callback(self, callback_id, text):
        self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)
