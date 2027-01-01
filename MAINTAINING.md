# Maintaining the page

Notes for the repository owner. Visitors only need the link in the README.

## Optional: update alerts (free)
When the patch notes really change (an edit or a new hotfix), the workflow can post something like *"📜 PoE2 patch notes updated (new hotfix: 1.0.0b): 12 new or changed lines"* plus the link. Set up either one, or both.
Secrets are added on GitHub under **Settings → Secrets and variables → Actions → New repository secret**. Nobody can read them back, not even in the logs.

### Discord
1. In your server, hover the channel → ⚙️ **Edit Channel → Integrations → Webhooks → New Webhook**. Optionally rename it (e.g. "PoE2 Patch Notes"), then click **Copy Webhook URL**.
2. Add the secret `DISCORD_WEBHOOK_URL` = that URL.

### Telegram
1. In Telegram, open **@BotFather**, send `/newbot`, and pick a name and a username ending in `bot`. BotFather replies with a **token** like `123456:ABC-…`.
2. Add the bot to the group your friends are in. For a channel, make it an admin there instead. Then send any message in that group.
3. Open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser, with your token in place of `<TOKEN>`. Find `"chat":{"id":…}`; a group id is a negative number like `-1001234567890`.
4. Add two secrets: `TELEGRAM_BOT_TOKEN` = the token, and `TELEGRAM_CHAT_ID` = that id.

### WhatsApp
There's no free way to post to a WhatsApp group automatically. The official WhatsApp Business API needs a Meta business account, and its messages are paid outside a narrow free tier. Free workarounds either message only yourself or break WhatsApp's terms. Use Discord or Telegram instead, and share the page link in WhatsApp by hand if you want to.

### Test it
On the **Actions** tab, open **Update patch notes page → Run workflow**, tick **Send a test message to Discord/Telegram** and run it. A "✅ Test alert" message should arrive within a minute or two. If it doesn't, open the run and read the **Build page** step: it says which channel failed. Real alerts are sent only when the notes have actually changed.

### One-off announcement
Write the message in `data/announce.txt` and push. The next workflow run posts it to Discord/Telegram once. Changing the text sends the new text once.

## Optional: automatic buff/nerf arrows for new lines
Without this, new or changed lines show up without arrows. You can ask Claude to tag them, or leave them as they are.
To tag them automatically, create an API key at https://platform.claude.com and add it as the repository secret `ANTHROPIC_API_KEY`. Only lines never seen before are sent, so a typical hotfix costs a few cents. Set a monthly spend limit in the Console if you want a hard cap.

## Rebuild by hand
On the **Actions** tab, open **Update patch notes page** and click **Run workflow** (tick **force** to rebuild even when nothing changed).

## How it works
- `build/build.py` reads the official Patch Notes list on pathofexile2.com. The newest "Content Update" post is the main page; newer patch-notes posts (hotfixes) appear above it, newest first.
- It rebuilds only when the notes changed. It also rebuilds once a day, so that icons, item slots and requirements that poe2db adds later fill in automatically.
- `data/` holds caches committed by the workflow: icons, item slots, requirements, and buff/nerf tags (keyed by the line's text, so they survive edits elsewhere in the post). Thanks to these, each run only asks poe2db about names it hasn't resolved yet.
- The output is `docs/index.html`: one self-contained file, which also works offline if you download it.
- `build/working.py` builds `docs/working-on.html` from GGG's news posts titled "What We Are Working On" (newest is the page, older ones become collapsed sections). A new or edited post triggers a rebuild and an alert.
- **Database** (the gold button on the right of the page tabs, and in the bar that stays on top when you scroll): three pages, `docs/database.html` (Base Items), `docs/database-gems.html` and `docs/database-ascendancies.html`.
  - `build/database.py` pulls the data from poe2db into `data/db_bases.json`, `data/db_gems.json` and `data/db_ascendancies.json`. There are two kinds of update:
    - **Full refresh**, 6 hours after GGG updates the patch notes (so poe2db has updated too), and every 3 days when there are no patches: reads every entry again. Each run gets about 30 minutes (`DB_BUDGET`); if that is not enough, the next runs carry on. If poe2db can't be reached, the old data stays and it tries again 6 hours later.
    - **Quick check** (under a minute), only in the first 6 hours after a patch: reads just poe2db's list pages, so new entries show up early.
  - **Safety check:** if poe2db suddenly lists over 20% fewer entries in a group (usually because its page layout changed), our old data stays, and the run is marked failed so GitHub emails you. This was added after a poe2db redesign silently removed all support gems on 29 December 2026.
  - poe2db no longer shows weapon categories for support gems. The known ones are kept in `data/support_cats.json`; new supports appear under Lineage or Other Supports until you add them there.
  - `build/dbpages.py` renders the three pages from that data on every rebuild.
  - Each base's own poe2db page is read once and kept in `data/db_cache.json` (game path, tags, drop level). That's how bases that aren't normal drops are left out: tagged `not_for_sale`, a game path ending in `Unique<n>` (only the base of one unique), or `Verisium` (Runeforged / Runemastered).
  - To refresh by hand: `python build/database.py` (or just `bases`, `gems` or `asc`), then `python build/dbpages.py`.

## Good to know
- **Ascendancy trees.** The interactive trees (Knight, Master at Arms, Assassin, Infiltrator) come from poe2db's official 1.0 data: tree art, node positions, icons, tooltips and granted skills. They're stored in `data/ascendancies.json` and are **not** refreshed by the scheduled build. If GGG changes an ascendancy, or a new one arrives, re-pull it on your PC and push:
  ```powershell
  python build/ascendancies.py Knight Master_at_Arms Assassin Infiltrator
  ```
  The names are poe2db page names. A new ascendancy also needs adding to `CLASS_OF` in `build/render.py`.
- **"Before 1.0" comparisons.** The old side of every before/now box comes from two snapshots of poe2db taken on launch day, before poe2db switched to 1.0 data. They're `data/uniques_old.json` (made by `build/uniques_old.py`) and `data/ascendancies_old.json` (made by `build/ascendancies.py --old`). poe2db no longer shows pre-1.0 versions, so these files can't be regenerated. Keep them. The "now" side (current unique tooltips) refreshes in the daily build.
- **New weapon base types.** The base-type tables come from `data/bases.json`, made by:
  ```powershell
  python build/bases.py One_Hand_Swords Two_Hand_Swords Daggers Traps
  ```
  Items poe2db tags `not_for_sale` (demigod items, skill-summoned blades) are left out, because they aren't normal drops.
- **Unofficial data source.** The patch notes come from the website's own data feed, which isn't a public API. If GGG changes it, the build fails, the old page stays up, and GitHub emails you about the failed run.
- **Keeping the timer alive.** GitHub pauses scheduled workflows in repositories with no activity for 60 days. The bot's own commits count, but between leagues you may need to click **Enable workflow** on the Actions tab.

## Run it on your own PC
```powershell
pip install -r requirements.txt
python build/build.py --force
```
Then open `docs/index.html`.
