# himma-posts

Posting bot for the Instagram page «همّة». Every day it sends the owner a Telegram preview; nothing is published without the owner's ✅.

- `posts/feed/NNN/` – the 174 reflection posts (JPEG pictures + `caption.txt`), posted daily at 21:00 (Abu Dhabi).
- `posts/stories/NN/` – the 49 hadith-only Stories, posted at 07:00 on Sun, Tue, Thu.
- `manifest.json` – the order of both lists. Made by `hadith-insta\6-tools\export_to_repo.ps1`; do not edit by hand.
- `state.json` – where the bot stands (written by the bot).
- `bot/` – the bot; `bot/config.json` holds the times.
- `SETUP.md` – one-time setup and daily use.

Run tests: `python -m unittest discover -s tests -t .`
