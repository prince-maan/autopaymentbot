# Telegram Auto UPI payments Bot

A self-hosted Telegram shop bot for selling digital courses, files and private-channel access.
Customers pay by UPI QR code, payments are verified automatically from bank SMS (or approved by an admin),
and access is granted by Telegram join requests. Everything is managed from a built-in web dashboard.

> Status: production-tested on a single Linux server (AWS EC2) with MongoDB Atlas.

---

## Features

**Selling**
- Courses / packs with text content, files, photos or private-channel access (single or multi-channel packs)
- Batches (several packs bought together)
- Discount offers (percentage codes with limits and expiry) and time-limited flash sales
- Live price check: the bot refuses a stale price and asks the customer to restart

**Payments**
- UPI QR per order with a unique payable amount (so each SMS can be matched to one order)
- Automatic verification from bank SMS forwarded by a companion Android app
- Manual approval, force approval and cancel from the dashboard or from the admin chat
- QR expiry timer; expired QR is removed and the customer can press "Verify Payment"

**Access control**
- Join-request gatekeeper: approved automatically for paying customers
- Re-Join: a customer who left a channel can join again once (configurable)
- Data Transfer: move a purchase history to another Telegram account once (configurable)
- Replacement channels for banned channel requests
- Ban list by Telegram ID or @username, with duration or permanent

**Messaging**
- Post-purchase messages with custom text, photo and extra buttons
- Customisable UPI QR message (text, button names, extra buttons)
- Broadcasts to all users with optional media and buttons, and delete-after-send
- Customisable bottom menu, "My Orders" page and a public live selling-proof feed
- Automatic cleanup of old bot messages, with a "flow" rule: each new step of a purchase flow removes the previous step message

**Operations**
- Web dashboard (login protected) with overview, orders, users, courses, offers, ban list, broadcasts, settings and bot setup
- Maintenance mode, content protection (no forward or save), course auto-delete timer
- Server load monitor (Linux only)
- App update check against a GitHub release
- Multi-admin support

---

## How a purchase works

```
Customer taps a pack
  -> bot checks price, creates an order (PENDING) and a unique amount
  -> UPI QR is sent (QR message, with Cancel / Chat buttons)
  -> customer pays
       a) SMS arrives  -> matched by amount -> order COMPLETED_AUTO
       b) admin approves -> COMPLETED_MANUAL
  -> QR message is deleted
  -> "Payment Done" message is sent (channel button or content)
  -> customer sends a join request -> gatekeeper approves -> "Request received"
  -> previous flow message is removed at every step
```

---

## Project structure

```
bot.py              Main file: boot settings, database, bot handlers, purchase flow, web routes
extra_features.py   Re-Join, Data Transfer, banned-channel replacement (installed by bot.py)
qr_generator.py     UPI QR image generation (frame + amount)
web/
  dashboard.html    Admin dashboard (single page, served by Flask)
  login.html        Dashboard login page
frame.png           QR frame image used by qr_generator.py
docs/
  ARCHITECTURE.md   Code map: where each feature lives and how data flows
requirements.txt    Python dependencies
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for a detailed map of the code.

---

## Requirements

- Python 3.10 or newer
- A Telegram bot token (from @BotFather)
- A MongoDB database (MongoDB Atlas free tier works)
- A UPI ID for receiving payments
- Optional: an Android SMS-forwarder app that posts bank SMS to the bot's webhook

---

## Quick start (local or server)

```bash
git clone https://github.com/<your-user>/<your-repo>.git
cd <your-repo>
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 1. Create the boot file

The bot reads its secrets from a file in your home folder, **not** from the code.
Copy `boot.example.json` to `~/.telegram_store_bot_boot.json` and fill it in:

```json
{
  "BOT_TOKEN": "123456:ABC-your-botfather-token",
  "MONGO_URI": "mongodb+srv://user:password@cluster.example.mongodb.net/",
  "DASHBOARD_USERNAME": "admin",
  "DASHBOARD_PASSWORD": "use-a-long-random-password"
}
```

Other settings (UPI ID, merchant name, admin IDs, channel IDs, QR expiry, chat link, etc.)
can be entered in the dashboard under **Settings → Bot setup**.

### 2. Run

```bash
python3 bot.py
```

Open the dashboard at `http://<server-ip>:<port>/dashboard` (the port comes from the `PORT` environment variable, default `10000`) and log in.

---

## Running on a Linux server (AWS EC2 example)

```bash
cd ~/mybot/<your-repo>
git pull
pkill -f bot.py
nohup python3 -u bot.py > bot.log 2>&1 &
tail -n 30 bot.log
```

Keep the bot's secrets only on the server. Never commit the boot file.

---

## Configuration

| Where | What |
|-------|------|
| `~/.telegram_store_bot_boot.json` | `BOT_TOKEN`, `MONGO_URI`, dashboard login |
| Dashboard → Bot setup | UPI ID, merchant name, admin Telegram IDs, DB channel, chat link, QR expiry |
| Dashboard → Settings | Maintenance, auto-clean, Re-Join / Transfer on or off, content protection |
| Dashboard → Bot messages | Text, photos and buttons of the QR, payment and "request received" messages |
| Dashboard → Re-Join & Transfer texts | English texts for Re-Join and Data Transfer flows |

Settings are stored in MongoDB and take effect without a restart, except "Bot setup" (which restarts the bot).

---

## Database collections

`users`, `orders`, `purchases`, `courses`, `batches`, `offers`, `banned_users`, `banned_channel_requests`,
`channel_logs`, `member_events`, `join_prompts`, `rejoin_usage`, `pending_transfers`, `transfer_logs`,
`broadcasts`, `sms_pool`, `admins`, `file_links`, `settings`.
Details are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Bot does not start | `tail -n 50 bot.log`; usually a wrong `BOT_TOKEN` or `MONGO_URI` |
| Dashboard shows old version | `git pull`, restart the bot, and refresh the browser |
| QR is not deleted after payment | Look for `QR delete` lines in `bot.log` |
| Payment not matched | The SMS amount must equal the order amount; see the SMS pool in the dashboard |
| Customer is not approved on join | Check the Gatekeeper and "Channel logs" in the dashboard |

---

## Security notes

- Never put tokens, passwords or database URLs in code or screenshots.
- Change the dashboard password from the default and use a long random one.
- The dashboard "Update code" button runs `git reset --hard` on the server. Make all code changes on GitHub first.
- Keep the Telegram admin list short; admins can approve and cancel orders.

---

## Contributing

1. Fork the repository and create a branch.
2. Keep changes small and focused on one feature.
3. Run `python3 -m py_compile bot.py extra_features.py qr_generator.py` before opening a pull request.
4. Describe what you changed and how you tested it.

Before changing code, read [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): it lists where each feature lives.

---

## Disclaimer

This project is provided as-is. Check the laws and Telegram's rules that apply to selling digital
content in your country before running a paid store.
