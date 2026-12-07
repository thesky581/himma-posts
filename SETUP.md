# Setup (once, about 30 minutes)

You do these steps yourself, because they involve your accounts and keys. Claude does everything else.
**Never send a key in the chat with Claude.** Keys go only into GitHub's Secrets page (step 5).

## 1. Instagram: switch to a Business account
In the Instagram app: **Profile → ☰ → Settings → Account type and tools → Switch to professional account → Business**.

## 2. Link a Facebook Page
- If you have no Page: on Facebook, **Menu → Pages → Create** (name it «همّة»).
- Link it: Instagram **Profile → Edit profile → Page → Connect** (choose the Page).

## 3. Meta developer app and the Instagram key
1. Go to **developers.facebook.com**, log in with the Facebook account that owns the Page, click **My Apps → Create app**.
2. Choose the use case for **managing everything on your Page / Instagram** (or **Other → Business**). Name it «himma-bot». The app can stay in development mode: it only posts to your own account.
3. Open **Tools → Graph API Explorer**. On the right:
   - **Meta App:** himma-bot
   - **User or Page:** User token
   - **Permissions:** add `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`, `business_management`
   - Click **Generate Access Token** and allow everything for your Page and Instagram account.
4. Make it last: click the **ⓘ** next to the token → **Open in Access Token Tool → Extend Access Token**. Copy the long token, paste it back into the Explorer's token box.
5. In the Explorer, run `me/accounts`. In the answer, find your Page: copy its **access_token** (this Page token does not expire). This is **IG_TOKEN**. Also note the Page **id**.
6. Run `PAGE_ID?fields=instagram_business_account` (put your Page id). The number inside is **IG_USER_ID**.

## 4. Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot`, give it a name («همّة - النشر») and a username ending in `bot`.
2. BotFather sends a key like `123456:ABC…`. This is **TG_TOKEN**.
3. Open your new bot and press **Start** (send `/start`). This lets it message you.

## 5. GitHub
1. Create a free account at **github.com** (if you have none).
2. Tell Claude when it's done; Claude will open a sign-in in the Terminal and create the repository `himma-posts`.
3. Put the keys in: repository page → **Settings → Secrets and variables → Actions → New repository secret**, three times:
   `TG_TOKEN`, `IG_TOKEN`, `IG_USER_ID`.
4. Claude then finds your Telegram chat id (not secret) and adds `TG_CHAT_ID`, and starts the practice runs.

## After setup
- First days run as practice (`DRY_RUN = 1`): previews and buttons work, but instead of posting the bot only says «(تجربة)».
- Then one real test post, approved by you. Then it runs by itself.

## Daily use
- 2:00 pm: preview on Telegram → **✅ انشر**, **✏️ عدّل** (send the new caption), or **⏭ أجّل** (comes back tomorrow).
- 9:00 pm: post goes out (if approved). Story: 7:00 am Sun / Tue / Thu.
- Late? Approving up to 3 hours after the time still posts it at once.
- `/status` what's next · `/pause` stop everything · `/resume` start again.
- After a Story goes up, add it to the Highlight «حديث» in the app.
- Picture wrong? Tell Claude; it remakes it and updates the repository.
