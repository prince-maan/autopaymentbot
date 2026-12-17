# Architecture and Code Map

This document explains how the bot is organised, where each feature lives, and where to change
things. It is written so that a new developer (or an AI assistant) can find the right place quickly.

---

## 1. Files at a glance

| File | Responsibility | Change it when... |
|------|----------------|-------------------|
| `bot.py` | Main program: boot settings, MongoDB, caches, bot handlers, purchase flow, Flask routes, background threads | You change core purchase, payment or admin logic |
| `extra_features.py` | Re-Join, Data Transfer, banned-channel replacement. Installed into `bot.py` by `install(globals())` | You change Re-Join, Transfer or their texts |
| `qr_generator.py` | Builds the UPI QR image on top of `frame.png` | You change the QR layout or fonts |
| `web/dashboard.html` | Whole admin dashboard (HTML, CSS, JavaScript in one file) | You change any dashboard screen |
| `web/login.html` | Dashboard login page | You change the login screen |
| `frame.png` | QR frame artwork | You change the QR design |
| `boot.example.json` | Template for the secrets file kept outside the repo | You add a new secret |

---

## 2. Map of `bot.py` (in order of appearance)

Search for the section title (the text between the `# ====` lines) to jump to it.

| Section title | What it contains |
|---------------|------------------|
| `BOOT SETTINGS` | Reads `~/.telegram_store_bot_boot.json`; builds the `CFG` dictionary |
| `WEB PAGES` | `_load_web()` loads `web/*.html` |
| `MULTI-ADMIN HELPERS` | Admin list, `is_admin()` |
| `MONGODB SETUP` | Creates the collection handles (`orders_col`, `courses_col`, ...) |
| `MAINTENANCE & AUTO-CLEAR` | Maintenance mode, auto-delete timers |
| `TEXT FORMATTING & ACTIVITY TRACKER` | `esc_html()`, message tracking for auto-clean |
| `FLOW MESSAGES` | `flow_replace()`: removes the previous step message of a purchase flow |
| `QR CODE` (moved) | Now in `qr_generator.py`; `bot.py` imports `generate_upi_qr` |
| `RATE LIMITER & STATE MANAGEMENT` | Anti-spam limiter, per-user state machine (`set_user_state` etc.) |
| `DYNAMIC PRICE & OFFER VALIDATION` | Price lookup, offer codes, flash sales |
| `BAN LIST` | Ban and unban users (dashboard and bot panel) |
| `BOTTOM MENU + MY ORDERS + LIVE FEED` | Customer menu buttons, "My Orders" page, public live feed |
| `GATEKEEPER: JOIN REQUEST HANDLER` | Approves join requests of paying customers |
| `COURSE SENDING & MENUS` | Sends packs to customers; `deliver_course_to_buyer()` is the main delivery function |
| `COMMANDS & HANDLERS` | `/start`, `/orders`, `/cancel` and the callback-button router |
| `FLASK WEB SERVER & API` | All `/dashboard/api/*` routes and the SMS webhook `/sms-webhook/<secret>` |
| `SERVER LOAD` | CPU and memory readings from `/proc` (Linux only) |
| `GLOBAL THREADS` | Background threads and the `if __name__ == "__main__"` start-up block |

At the bottom of the file, `extra_features.install(globals())` is called. That is how
`extra_features.py` adds its handlers and dashboard parts without changing the core file.

---

## 3. Data model (MongoDB)

| Collection | Main fields | Meaning |
|------------|-------------|---------|
| `courses` | `course_id`, `title`, `price`, `secret_text`, `channel_id`, `channel_ids` | A sellable pack |
| `batches` | `batch_id`, `course_ids` | Several packs sold together |
| `orders` | `order_id`, `user_id`, `chat_id`, `course_id`, `amount`, `status`, `qr_msg_id`, `created_at` | One payment attempt. Status: `PENDING`, `EXPIRED`, `COMPLETED_AUTO`, `COMPLETED_MANUAL`, `CANCELLED` |
| `purchases` | `user_id`, `course_id`, `date`, `item_info` | Customer history (used by My Orders and Re-Join) |
| `sms_pool` | `amount`, `raw_text`, `status` (`UNUSED` or `PROCESSED`) | Bank SMS waiting to be matched |
| `offers` | `code`, `percent`, `limit`, `per_user`, `expires_at` | Discount codes |
| `banned_users` | `user_id`, `username`, `until` | Ban list |
| `banned_channel_requests` | `req_id`, `user_id`, `status`, `assigned_channel_id` | Replacement requests for banned channels |
| `join_prompts` | `user_id`, `course_id`, `msg_id`, `pending_chats` | The "Send Request" message to delete when the join happens |
| `rejoin_usage`, `pending_transfers`, `transfer_logs` | | Re-Join and Data Transfer records (`extra_features.py`) |
| `channel_logs`, `member_events` | | Join and leave history |
| `broadcasts` | | Sent broadcasts (so they can be deleted later) |
| `settings` | one document per key (`_id`) | `system_settings`, `success_msg_cfg`, `qr_msg_cfg`, `extra_texts`, `menu_config`, `config` ... |

Settings are read through `get_cached_setting(key)`, which caches for a short time.
Call `invalidate_cache(key)` after you write a setting.

---

## 4. Main flows

### 4.1 Purchase (QR and automatic verification)
1. Customer taps a pack button → `COURSE SENDING & MENUS` checks the price and the offer.
2. `_bg_pay_upi()` (inside the callback router) creates an order with a unique amount
   (`generate_unique_amount`) and an `orders` record with status `PENDING`.
3. The QR message is sent (`generate_upi_qr` + `get_qr_cfg()` for text and buttons). Its ID is saved in
   `orders.qr_msg_id`. A timer (`expire_qr`) runs for `QR_EXPIRY_SECONDS`.
4. An SMS arrives at `/sms-webhook/<secret>` → `sms_webhook()` saves it in `sms_pool` and matches the amount to a pending order.
5. `deliver_course_to_buyer()`:
   - marks the order completed,
   - deletes the QR message (IDs from the database and the order),
   - sends the "Payment Done" message (`get_success_cfg()`; photo and buttons supported),
   - records the purchase.
6. Admin approval (`ch_app_`, `paydone_`, dashboard approve) follows the same delivery function with `is_manual=True`.

### 4.2 Join request (gatekeeper)
- Telegram sends a `chat_join_request` update.
- The gatekeeper approves it if the user has a completed purchase for that channel.
- `send_request_received()` sends the "Request received" message and removes the previous step message.

### 4.3 Flow messages (auto-clean rule)
- Any message that belongs to a purchase step is sent through `flow_replace(chat_id, msg_id)`.
- The previous flow message of that chat is deleted only after the new one is sent.
- Used by: Payment Done, Request received, Re-Join and Transfer messages (`send_clean` in `extra_features.py`).
- Not used by: the QR (it has its own lifetime), course content, My Orders, broadcasts.

### 4.4 Re-Join and Data Transfer (`extra_features.py`)
- Re-Join: `inspect_user_channels()` checks which channels the user left; `handle_rejoin_do()` creates a
  join link and the join request is approved automatically. Limit: once per channel (`rejoin_usage`).
- Transfer: `_transfer_text_handler()` asks for the target @username, waits for the target to start the bot,
  then `execute_data_transfer()` moves the purchase records. Pending transfers use an atomic claim so
  they cannot run twice.

### 4.5 Dashboard
- `web/dashboard.html` is one page. It has a navigation list (`NAV`), one template per screen
  (`SHELL`), one data loader per screen (`FETCH`) and one renderer per screen (`RENDER`).
- The Flask API is protected by `@require_auth`. Login is handled by `/dashboard/login`.
- Each screen calls `/dashboard/api/...` routes defined in `bot.py` or `extra_features.py`.

---

## 5. "Where do I change...?" table

| I want to change... | Go to |
|---------------------|-------|
| Text of the Payment Done / Request received messages | Dashboard → Bot messages (or `get_success_cfg` in `bot.py`) |
| Text, buttons or photo of the QR message | Dashboard → Bot messages (`get_qr_cfg` and the QR block in `_bg_pay_upi`) |
| Re-Join or Transfer texts | Dashboard → Re-Join & Transfer texts (`get_extra_texts` in `extra_features.py`) |
| QR design, fonts, amount position | `qr_generator.py` and `frame.png` |
| Dashboard look and layout | `web/dashboard.html` (CSS at the top, screens in the script at the bottom) |
| Dashboard login screen | `web/login.html` |
| A new dashboard screen | Add an entry to `NAV`, `TITLES`, `SUBS`, `SHELL`, `FETCH`, `RENDER` in `dashboard.html`, and an API route in `bot.py` |
| Bottom menu buttons | Dashboard → Menu & live feed (`MENU_DEFAULT` in `bot.py`) |
| Maximum time before deleting old chat messages | Dashboard → Settings (`get_cleanup_settings`) |
| Matching of bank SMS to orders | `sms_webhook()` in `bot.py` (section `FLASK WEB SERVER & API`) |

---

## 6. Adding a new feature (recommended pattern)

1. Put the feature code in `extra_features.py` inside `install(g)`. Use `g["name"]` to reach globals from `bot.py`.
2. Register its handlers with `g["bot"]`, its routes with `@app.route(...)`, and its dashboard parts by
   patching `DASHBOARD_HTML` (see the existing `extra-texts` patch as an example).
3. Keep new collections and settings keys under a clear prefix so they are easy to find.
4. Document the feature in this file and in the README feature list.

---

## 7. Known limits

- `bot.py` is still a large file. Long-term plan: move the purchase flow and dashboard API into
  separate modules (`handlers/`, `api/`) once each part has tests.
- The bot is designed for one running instance. Do not run two copies against the same bot token.
- Telegram rate limits apply to broadcasts and the live feed. Their `sleep()` calls are intentional.

---

## 8. Glossary

- **Pack / course**: a product sold by the bot.
- **Order**: one payment attempt for one pack.
- **Flow message**: a message that belongs to the current purchase step; the previous one is removed.
- **Gatekeeper**: the handler that approves join requests.
- **Replacement channel**: a new channel given to a customer when their channel is banned.
