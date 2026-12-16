# extra_features.py
# Re-Join और Data Transfer फीचर।
# bot.py में यह दो लाइनें रहें (DASHBOARD_HTML के बाद, app.run से पहले):
#   import extra_features
#   extra_features.install(globals())

import re
import time
import threading
import uuid
from datetime import datetime, timezone, timedelta
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup


DEFAULT_TEXTS = {
    "rejoin_intro": (
        "🔄 <b>Channel Re-Join Center</b>\n\n"
        "Left a channel by mistake or facing a banned channel?\n"
        "Tap <b>Re-Join Now</b> below — we'll scan your purchased channels and show your status right away. 👇"
    ),
    "rejoin_ready": (
        "✨ <b>Re-Join Link Ready!</b>\n\n"
        "📺 <b>Channel:</b> {channel}\n"
        "Tap the button below to send a join request — you'll be <b>auto-approved</b> instantly! ⚡\n\n"
        "<i>Note: Re-join works only once per channel.</i>"
    ),
    "rejoin_limit": (
        "⛔ <b>Re-Join Limit Reached</b>\n\n"
        "You have already used your one-time re-join for this channel.\n"
        "Please contact the admin if you need further help. 💬"
    ),
    "rejoin_banned_req": (
        "📩 <b>Replacement Request Submitted!</b>\n\n"
        "🚫 <b>Channel:</b> {channel} is currently unavailable/banned.\n"
        "⏳ You've been added to our <b>waiting list</b>. As soon as a replacement channel is assigned, you'll receive an instant invite here! 🔔"
    ),
    "transfer_rules": (
        "🔀 <b>Account Data Transfer</b>\n\n"
        "Move all your purchased channels & records to another Telegram account.\n\n"
        "📌 <b>Please read before continuing:</b>\n"
        "• <b>One-time only:</b> Once sent, you cannot transfer again.\n"
        "• <b>Locked after transfer:</b> The receiver cannot transfer forward or back.\n"
        "• <b>Full shift:</b> Transferred items are removed from this account and moved to the new one.\n"
        "• <b>Safe merge:</b> Existing purchases on the target account stay untouched.\n\n"
        "Ready to continue? Tap <b>Transfer Now</b> below. 👇"
    ),
    "transfer_locked": (
        "🔒 <b>Transfer Locked</b>\n\n"
        "Data transfer is strictly a one-time feature.\n"
        "This account has already used its transfer limit and cannot send or receive again. 💬"
    ),
    "transfer_ask_user": (
        "✏️ <b>Enter Target Account</b>\n\n"
        "Please send the <b>@username</b> of the account where you want to transfer your data.\n"
        "<i>(Example: @newaccount)</i>"
    ),
    "transfer_confirm": (
        "⚠️ <b>Confirm Data Transfer</b>\n\n"
        "Are you sure you want to move all your data to <b>{target}</b>?\n"
        "This action is <b>permanent</b> and cannot be undone."
    ),
    "transfer_wait_start": (
        "🔗 <b>One Quick Step Left!</b>\n\n"
        "The target account hasn't started this bot yet.\n"
        "Open the link below from that account and press <b>Start</b> — your transfer will complete automatically! ⚡\n\n"
        "<code>{link}</code>"
    ),
    "transfer_success_sender": (
        "🎉 <b>Data Transfer Successful!</b>\n\n"
        "All your eligible channels & records have been securely moved to the new account. ✅"
    ),
    "transfer_success_receiver": (
        "🎉 <b>Data Transfer Received!</b>\n\n"
        "Your transferred channels & records are now active on this account.\n"
        "Open <b>📦 My Orders</b> and tap <b>🔄 Re-Join</b> anytime to get your join links! ⚡"
    ),
}


def install(g):
    if not g.get("DB_READY"):
        return

    bot = g["bot"]
    app = g["app"]
    db = g["db"]
    users_col = g["users_col"]
    courses_col = g["courses_col"]
    purchases_col = g["purchases_col"]
    settings_col = g["settings_col"]
    channel_logs_col = g["channel_logs_col"]
    member_events_col = g["member_events_col"]
    get_ist_time = g["get_ist_time"]
    get_cached_setting = g["get_cached_setting"]
    get_cached_course = g["get_cached_course"]
    invalidate_cache = g["invalidate_cache"]
    orig_send_message = g["orig_send_message"]
    esc_html = g["esc_html"]
    channel_title_for = g["channel_title_for"]
    course_join_pairs = g["course_join_pairs"]
    extract_invite_link = g["extract_invite_link"]
    purchase_amount = g["purchase_amount"]
    send_request_received = g["send_request_received"]
    set_user_state = g["set_user_state"]
    get_user_state = g["get_user_state"]
    clear_user_state = g["clear_user_state"]
    _norm_uname = g["_norm_uname"]
    require_auth = g["require_auth"]
    get_footer_text = g["get_footer_text"]
    kbtn = g["kbtn"]
    is_banned = g["is_banned"]
    is_admin = g["is_admin"]
    is_maintenance_mode = g["is_maintenance_mode"]

    rejoin_usage_col = db["rejoin_usage"]
    banned_requests_col = db["banned_channel_requests"]
    pending_transfers_col = db["pending_transfers"]
    transfer_logs_col = db["transfer_logs"]
    try:
        rejoin_usage_col.create_index([("user_id", 1), ("channel_id", 1)], unique=True)
        banned_requests_col.create_index([("user_id", 1), ("channel_id", 1), ("course_id", 1)])
        pending_transfers_col.create_index("expires_at_dt", expireAfterSeconds=0)
        pending_transfers_col.create_index([("to_user_id", 1), ("status", 1)])
        pending_transfers_col.create_index([("to_username", 1), ("status", 1)])
    except Exception:
        pass

    g["BOTTOM_MENU_ON"] = True

    # ---------- सेटिंग्स और टेक्स्ट ----------
    def get_extra_texts():
        saved = get_cached_setting("extra_features_texts") or {}
        out = dict(DEFAULT_TEXTS)
        for k in DEFAULT_TEXTS:
            if saved.get(k):
                out[k] = str(saved[k])
        return out

    def is_rejoin_enabled():
        return bool((get_cached_setting("system_settings") or {}).get("enable_rejoin", True))

    def is_transfer_enabled():
        return bool((get_cached_setting("system_settings") or {}).get("enable_data_transfer", True))

    def get_transfer_timeout_minutes():
        try:
            return max(2, int((get_cached_setting("system_settings") or {}).get("transfer_timeout_minutes", 10)))
        except (TypeError, ValueError):
            return 10

    def send_clean(chat_id, text, reply_markup=None, msg_type="general"):
        try:
            return bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML", msg_type=msg_type)
        except Exception:
            return bot.send_message(chat_id, re.sub(r"<[^>]*>", "", text), reply_markup=reply_markup, msg_type=msg_type)

    def blocked(uid, uname=None):
        return is_banned(uid, uname) or (is_maintenance_mode() and not is_admin(uid))

    # ---------- Channel helpers ----------
    def is_channel_dead(channel_id):
        """सिर्फ़ असली Telegram errors पर channel को dead मानें (network या flood error पर नहीं)"""
        if channel_id is None:
            return False
        try:
            return not bool(bot.get_chat(int(channel_id)))
        except Exception as e:
            low = str(e).lower()
            return any(k in low for k in ("chat not found", "was kicked", "forbidden", "not a member"))

    def get_or_create_join_link(channel_id, fallback_url=""):
        if channel_id is not None:
            try:
                inv = bot.create_chat_invite_link(int(channel_id), creates_join_request=True)
                if inv and inv.invite_link:
                    return inv.invite_link
            except Exception:
                pass
        return fallback_url

    def user_purchased_course_ids(user_id):
        cids, seen = [], set()
        for p in purchases_col.find({"user_id": user_id}).sort("_id", 1):
            cid = str(p.get("item_info", "")).split(" | ")[0].strip()
            if cid and cid not in seen:
                seen.add(cid)
                cids.append(cid)
        return cids

    def has_used_rejoin(user_id, channel_id):
        if channel_id is None:
            return False
        return bool(rejoin_usage_col.find_one({"user_id": user_id, "channel_id": int(channel_id), "used": True}))

    def inspect_user_channels(user_id):
        res = {"joined": [], "not_joined": [], "left_ok": [], "left_ex": [], "banned": []}
        seen = set()
        for cid in user_purchased_course_ids(user_id):
            course = get_cached_course(cid)
            if not course:
                continue
            for pr in course_join_pairs(course):
                ch_id = pr.get("chat_id")
                if ch_id is None:
                    continue  # text pack, channel नहीं है
                key = (cid, ch_id)
                if key in seen:
                    continue
                seen.add(key)
                item = {"course_id": cid, "channel_id": ch_id,
                        "channel_name": pr.get("name") or channel_title_for(course),
                        "url": pr.get("url", "")}
                if is_channel_dead(ch_id):
                    res["banned"].append(item)
                    continue
                last_ev = member_events_col.find_one(
                    {"user_id": user_id, "course_id": cid, "chat_id": int(ch_id)},
                    sort=[("ts", -1), ("_id", -1)])
                ev = (last_ev or {}).get("event")
                if ev == "joined":
                    res["joined"].append(item)
                elif ev == "left":
                    res["left_ex" if has_used_rejoin(user_id, ch_id) else "left_ok"].append(item)
                else:
                    res["not_joined"].append(item)
        return res

    # ---------- Re-Join ----------
    def start_rejoin_flow(user_id):
        if not is_rejoin_enabled():
            send_clean(user_id, "⚠️ <b>Re-Join is currently disabled by the admin.</b>")
            return
        tx = get_extra_texts()
        markup = InlineKeyboardMarkup().row(InlineKeyboardButton("🔄 Re-Join Now", callback_data="rejoin_check_now"))
        send_clean(user_id, tx["rejoin_intro"], reply_markup=markup)

    def run_rejoin_check(chat_id, user_id):
        info = inspect_user_channels(user_id)
        lines = ["📋 <b>Your Channel Status</b>\n"]
        if info["joined"]:
            lines.append("✅ <b>Active / Joined:</b>\n" + "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["joined"]))
        if info["not_joined"]:
            lines.append("\n⏳ <b>Not joined yet</b> (purchase message का link use करें):\n" +
                         "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["not_joined"]))
        if info["left_ok"]:
            lines.append("\n🔄 <b>Left (Re-Join Available):</b>\n" + "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["left_ok"]))
        if info["left_ex"]:
            lines.append("\n⛔ <b>Left (Limit Reached):</b>\n" + "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["left_ex"]))
        if info["banned"]:
            lines.append("\n🚫 <b>Banned / Unavailable:</b>\n" + "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["banned"]))
        if not any(info.values()):
            lines.append("ℹ️ No purchased channels found on your account.")

        markup = InlineKeyboardMarkup()
        for it in info["left_ok"][:8]:
            markup.row(InlineKeyboardButton(f"🔄 Re-Join · {it['channel_name'][:30]}",
                                            callback_data=f"rj_do_{it['course_id']}_{it['channel_id']}"))
        for it in info["banned"][:8]:
            markup.row(InlineKeyboardButton(f"📩 Request Replacement · {it['channel_name'][:24]}",
                                            callback_data=f"rj_req_{it['course_id']}_{it['channel_id']}"))
        send_clean(chat_id, "\n".join(lines), reply_markup=markup if markup.keyboard else None)

        if info["left_ex"] and not info["left_ok"]:
            m_ex = InlineKeyboardMarkup()
            if g.get("CHAT_LINK"):
                m_ex.row(InlineKeyboardButton("💬 Contact Admin", url=g["CHAT_LINK"]))
            send_clean(chat_id, get_extra_texts()["rejoin_limit"], reply_markup=m_ex if m_ex.keyboard else None)

    def handle_banned_req(chat_id, user_id, course_id, channel_id):
        course = get_cached_course(course_id) or {}
        ch_name = channel_title_for(course)
        uname = (users_col.find_one({"user_id": user_id}) or {}).get("username") or ""

        if banned_requests_col.find_one({"user_id": user_id, "course_id": course_id,
                                         "channel_id": channel_id, "status": "WAITING"}):
            send_clean(chat_id, f"ℹ️ Your replacement request for <b>{esc_html(ch_name)}</b> is already in the waiting list. ⏳")
            return

        req_id = "req_" + str(uuid.uuid4())[:6]
        now_str = get_ist_time()
        banned_requests_col.insert_one({
            "req_id": req_id, "user_id": user_id, "username": uname,
            "course_id": course_id, "channel_id": channel_id, "channel_name": ch_name,
            "status": "WAITING", "created_at": now_str, "created_ts": time.time(),
        })
        channel_logs_col.insert_one({
            "user_id": user_id, "first_name": uname or f"User ({user_id})", "username": uname or "None",
            "course_id": course_id, "channel_name": ch_name, "status": "BANNED_REQUEST_WAITING", "date": now_str,
        })
        try:
            orig_send_message(
                g["DB_CHANNEL_ID"],
                f"🚫 <b>[BANNED CHANNEL REQUEST]</b>\n\n🆔 <code>{req_id}</code>\n👤 @{esc_html(uname) if uname else 'None'} (<code>{user_id}</code>)\n📺 <b>Channel:</b> {esc_html(ch_name)} (<code>{channel_id}</code>)\n📚 <b>Pack:</b> <code>{esc_html(course_id)}</code>\n⏳ <b>Status:</b> Waiting\n⏰ {now_str}",
                parse_mode="HTML",
            )
        except Exception:
            pass
        send_clean(chat_id, get_extra_texts()["rejoin_banned_req"].replace("{channel}", esc_html(ch_name)))

    def handle_rejoin_do(chat_id, user_id, course_id, channel_id):
        if not is_rejoin_enabled():
            send_clean(chat_id, "⚠️ <b>Re-Join is currently disabled.</b>")
            return
        if not purchases_col.find_one({"user_id": user_id,
                                       "item_info": {"$regex": "^" + re.escape(course_id) + r" \|"}}):
            send_clean(chat_id, "❌ <b>Purchase record not found.</b>")
            return
        if is_channel_dead(channel_id):
            handle_banned_req(chat_id, user_id, course_id, channel_id)
            return
        tx = get_extra_texts()
        if has_used_rejoin(user_id, channel_id):
            m_ex = InlineKeyboardMarkup()
            if g.get("CHAT_LINK"):
                m_ex.row(InlineKeyboardButton("💬 Contact Admin", url=g["CHAT_LINK"]))
            send_clean(chat_id, tx["rejoin_limit"], reply_markup=m_ex if m_ex.keyboard else None)
            return
        course = get_cached_course(course_id) or {}
        ch_name = channel_title_for(course)
        fallback = next((p["url"] for p in course_join_pairs(course)
                         if p.get("chat_id") == channel_id and p.get("url")), "") \
            or extract_invite_link(course.get("secret_text", ""))
        link = get_or_create_join_link(channel_id, fallback)
        markup = InlineKeyboardMarkup()
        if link:
            markup.row(InlineKeyboardButton(f"📢 Send Join Request · {ch_name[:26]}", url=link))
        send_clean(chat_id, tx["rejoin_ready"].replace("{channel}", esc_html(ch_name)),
                   reply_markup=markup if markup.keyboard else None)

    # ---------- Data Transfer ----------
    def user_has_transfer_lock(user_id):
        u = users_col.find_one({"user_id": user_id}, {"has_sent_transfer": 1, "has_received_transfer": 1}) or {}
        return bool(u.get("has_sent_transfer") or u.get("has_received_transfer"))

    def auto_erase_transfer(user_id):
        st = get_user_state(user_id)
        if st and st.get("step") in ("WAITING_TRANSFER_USERNAME", "WAITING_TRANSFER_CONFIRM"):
            clear_user_state(user_id)
            pending_transfers_col.delete_many({"from_user_id": user_id, "status": "WAITING_TARGET_START"})

    def start_transfer_flow(user_id):
        if not is_transfer_enabled():
            send_clean(user_id, "⚠️ <b>Data Transfer is currently disabled by the admin.</b>")
            return
        tx = get_extra_texts()
        if user_has_transfer_lock(user_id):
            m_lk = InlineKeyboardMarkup()
            if g.get("CHAT_LINK"):
                m_lk.row(InlineKeyboardButton("💬 Contact Admin", url=g["CHAT_LINK"]))
            send_clean(user_id, tx["transfer_locked"], reply_markup=m_lk if m_lk.keyboard else None)
            return
        send_clean(user_id, tx["transfer_rules"],
                   reply_markup=InlineKeyboardMarkup().row(InlineKeyboardButton("🚀 Transfer Now", callback_data="tr_start_now")))

    def kick_best_effort(channel_id, user_id):
        if channel_id is None:
            return
        try:
            bot.ban_chat_member(int(channel_id), int(user_id))
            time.sleep(0.2)
            bot.unban_chat_member(int(channel_id), int(user_id))
        except Exception:
            pass

    def execute_data_transfer(from_uid, to_uid, to_uname=""):
        if user_has_transfer_lock(from_uid) or user_has_transfer_lock(to_uid):
            return False, "Transfer lock active"
        user_purchases = list(purchases_col.find({"user_id": from_uid}).sort("_id", 1))
        if not user_purchases:
            return False, "No purchases found to transfer"

        from_uname = (users_col.find_one({"user_id": from_uid}) or {}).get("username") or ""
        res_to_uname = (users_col.find_one({"user_id": to_uid}) or {}).get("username") or to_uname or ""

        transferred, total_amt = [], 0.0
        for p in user_purchases:
            cid = str(p.get("item_info", "")).split(" | ")[0].strip()
            r_str = purchase_amount(p) or "0"
            try:
                total_amt += float(r_str)
            except ValueError:
                pass
            course = get_cached_course(cid) or {}
            ch_label = channel_title_for(course) if course else (p.get("title") or cid)
            transferred.append({"course_id": cid, "channel_name": ch_label, "rate": r_str})

            if not purchases_col.find_one({"user_id": to_uid, "item_info": {"$regex": "^" + re.escape(cid) + r" \|"}}):
                purchases_col.insert_one({
                    "user_id": to_uid,
                    "username": f"@{res_to_uname}" if res_to_uname else f"User ({to_uid})",
                    "item_info": p.get("item_info", f"{cid} | Rate: ₹{r_str} | TRANSFERRED"),
                    "date": get_ist_time(),
                    "title": p.get("title") or ch_label,
                    "link": p.get("link", ""),
                    "transferred_from": from_uid,
                })
            purchases_col.delete_one({"_id": p["_id"]})
            for pr in course_join_pairs(course):
                kick_best_effort(pr.get("chat_id"), from_uid)

        # पुराने उपयोगकर्ता की member events नए खाते में, फिर पुराने से हटाएँ
        # (kick से बनी "left" events भी हट जाएँगी)
        for ev in member_events_col.find({"user_id": from_uid}).sort("ts", 1):
            member_events_col.insert_one({
                "user_id": to_uid, "course_id": ev.get("course_id"), "chat_id": ev.get("chat_id"),
                "event": ev.get("event"), "date": ev.get("date") or get_ist_time(),
                "ts": ev.get("ts") or time.time(), "transferred_from": from_uid,
            })
        member_events_col.delete_many({"user_id": from_uid})

        for rj in rejoin_usage_col.find({"user_id": from_uid, "used": True}):
            rejoin_usage_col.update_one(
                {"user_id": to_uid, "channel_id": rj["channel_id"]},
                {"$set": {"used": True, "used_at": rj.get("used_at") or get_ist_time(), "transferred_from": from_uid}},
                upsert=True)
        for br in banned_requests_col.find({"user_id": from_uid}):
            banned_requests_col.insert_one({
                "req_id": "req_" + str(uuid.uuid4())[:6], "user_id": to_uid, "username": res_to_uname,
                "course_id": br.get("course_id"), "channel_id": br.get("channel_id"),
                "channel_name": br.get("channel_name"), "status": br.get("status", "WAITING"),
                "assigned_channel_id": br.get("assigned_channel_id"),
                "assigned_channel_name": br.get("assigned_channel_name"),
                "assigned_link": br.get("assigned_link"),
                "created_at": br.get("created_at") or get_ist_time(),
                "created_ts": time.time(), "transferred_from": from_uid,
            })

        now_str = get_ist_time()
        users_col.update_one({"user_id": from_uid}, {"$set": {"has_sent_transfer": True, "transferred_to": to_uid, "transferred_at": now_str}}, upsert=True)
        users_col.update_one({"user_id": to_uid}, {"$set": {"has_received_transfer": True, "transferred_from": from_uid, "transferred_at": now_str}}, upsert=True)
        invalidate_cache(f"user_{from_uid}")
        invalidate_cache(f"user_{to_uid}")

        transfer_logs_col.insert_one({
            "from_user_id": from_uid, "from_username": from_uname,
            "to_user_id": to_uid, "to_username": res_to_uname,
            "items": transferred, "total_amount": round(total_amt, 2),
            "created_at": now_str, "created_ts": time.time(),
        })
        for it in transferred:
            channel_logs_col.insert_one({
                "user_id": to_uid, "first_name": f"Transfer {from_uid}->{to_uid}",
                "username": res_to_uname or "None", "course_id": it["course_id"],
                "channel_name": it["channel_name"], "status": f"TRANSFERRED_₹{it['rate']}", "date": now_str,
            })

        try:
            lines = "\n".join(f"• {esc_html(i['channel_name'])} — <b>₹{esc_html(i['rate'])}</b>" for i in transferred)
            orig_send_message(
                g["DB_CHANNEL_ID"],
                f"🔀 <b>[DATA TRANSFER COMPLETED]</b>\n\n📤 <b>From:</b> @{esc_html(from_uname) if from_uname else 'None'} (<code>{from_uid}</code>)\n📥 <b>To:</b> @{esc_html(res_to_uname) if res_to_uname else 'None'} (<code>{to_uid}</code>)\n💰 <b>Total:</b> ₹{round(total_amt, 2)}\n\n{lines}\n⏰ {now_str}",
                parse_mode="HTML",
            )
        except Exception:
            pass

        tx = get_extra_texts()
        send_clean(from_uid, tx["transfer_success_sender"])
        send_clean(to_uid, tx["transfer_success_receiver"])
        return True, "OK"

    # ---------- My Orders (Re-Join और Transfer बटन के साथ) ----------
    def _new_send_my_orders(user_id, first_name):
        purchases = list(purchases_col.find({"user_id": user_id}).sort("_id", 1))
        info_cache = {}

        def label(cid):
            if cid not in info_cache:
                c = courses_col.find_one({"course_id": cid}, {"channel_name": 1, "title": 1, "channel_id": 1, "channel_ids": 1}) or {}
                info_cache[cid] = channel_title_for(c) if c else cid
            return info_cache[cid]

        lines = ["📋 <b>MY ORDER LIST</b>", "━━━━━━━━━━━━━━", "",
                 f"👤 <b>{esc_html(first_name or 'User')}</b>",
                 f"🛍 Total purchases: <b>{len(purchases)}</b>", "",
                 "💸 <b>My purchases :-</b>", ""]
        if not purchases:
            lines.append("You have no purchases yet.")
        for i, p in enumerate(purchases[:20], 1):
            cid = str(p.get("item_info", "")).split(" | ")[0]
            lines += [f"<b>{i}. Order :-</b>",
                      f"   📡 Channel : {esc_html(label(cid))}",
                      f"   💰 Amount : ₹{esc_html(purchase_amount(p))}",
                      f"   🗓️ Date : {esc_html(p.get('date', ''))}", ""]

        last = {}
        for e in member_events_col.find({"user_id": user_id}).sort("ts", 1):
            last[e.get("course_id")] = e
        left = sorted([e for e in last.values() if e.get("event") == "left"], key=lambda e: e.get("ts", 0), reverse=True)
        if left:
            lines += ["━━━━━━━━━━━━━━", "", "🕘 <b>Channel left</b>", ""]
            for i, e in enumerate(left[:20], 1):
                lines += [f"<b>{i}. Channel left :-</b>",
                          f"   📡 Channel : {esc_html(label(e.get('course_id', '')))}",
                          f"   🗓️ Date : {esc_html(e.get('date', ''))}", ""]

        footer = get_footer_text()
        if footer:
            lines += [footer]

        text = "\n".join(lines).rstrip()
        if len(text) > 3900:
            text = text[:3900] + "…"
        chat_link = g.get("CHAT_LINK", "")
        link = chat_link if str(chat_link).startswith(("http", "tg://")) else f"tg://user?id={g.get('ADMIN_ID')}"

        markup = InlineKeyboardMarkup()
        extra_row = []
        if is_rejoin_enabled():
            extra_row.append(InlineKeyboardButton("🔄 Re-Join", callback_data="start_rejoin_menu"))
        if is_transfer_enabled():
            extra_row.append(InlineKeyboardButton("🔀 Transfer Data", callback_data="start_transfer_menu"))
        if extra_row:
            markup.row(*extra_row)
        markup.row(kbtn("💬 Contact Admin", url=link))

        try:
            orig_send_message(user_id, text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
        except Exception:
            try:
                orig_send_message(user_id, re.sub(r"<[^>]*>", "", text), reply_markup=markup, disable_web_page_preview=True)
            except Exception:
                pass

    g["send_my_orders"] = _new_send_my_orders

    # ---------- /start: transfer का pending claim ----------
    for h in bot.message_handlers:
        if "commands" in h.get("filters", {}) and "start" in (h["filters"]["commands"] or []):
            _orig_start = h["function"]

            def _wrapped_start(message, _orig=_orig_start):
                uid = message.chat.id
                uname_c = _norm_uname(getattr(message.from_user, "username", ""))
                if blocked(uid, uname_c):
                    return _orig(message)
                if is_transfer_enabled():
                    q_w = [{"to_user_id": uid, "status": "WAITING_TARGET_START"}]
                    if uname_c:
                        q_w.append({"to_username": uname_c, "status": "WAITING_TARGET_START"})
                    pend = pending_transfers_col.find_one({"$or": q_w, "expires_at_dt": {"$gt": datetime.now(timezone.utc)}})
                    if pend:
                        claimed = pending_transfers_col.find_one_and_update(
                            {"_id": pend["_id"], "status": "WAITING_TARGET_START"},
                            {"$set": {"status": "PROCESSING", "to_user_id": uid}})
                        if claimed:
                            ok, why = execute_data_transfer(pend["from_user_id"], uid, uname_c)
                            pending_transfers_col.update_one({"_id": pend["_id"]},
                                {"$set": {"status": "COMPLETED" if ok else "FAILED", "reason": why}})
                            if ok:
                                return
                            send_clean(pend["from_user_id"], f"⚠️ <b>Transfer नहीं हो पाया:</b> {esc_html(why)}")
                            return _orig(message)
                return _orig(message)

            h["function"] = _wrapped_start
            break

    # ---------- Transfer: username लिखने वाला handler ----------
    def _transfer_text_handler(message):
        uid = message.chat.id
        if blocked(uid, getattr(message.from_user, "username", None)) or not is_transfer_enabled() or user_has_transfer_lock(uid):
            clear_user_state(uid)
            return
        raw = (message.text or "").strip()
        clean_u = _norm_uname(raw)
        t_uid = int(raw) if raw.isdigit() else None
        if not t_uid and not re.fullmatch(r"[A-Za-z0-9_]{3,64}", clean_u):
            send_clean(uid, "❌ Please enter a valid <b>@username</b> (e.g. <code>@username</code>).")
            return
        if t_uid == uid or (clean_u and clean_u == _norm_uname(getattr(message.from_user, "username", ""))):
            send_clean(uid, "❌ You cannot transfer data to the same account.")
            return
        set_user_state(uid, "WAITING_TRANSFER_CONFIRM", order_id=clean_u, amount_key=str(t_uid or ""))
        threading.Timer(get_transfer_timeout_minutes() * 60, auto_erase_transfer, args=(uid,)).start()
        disp = f"@{clean_u}" if clean_u else str(t_uid)
        m = InlineKeyboardMarkup().row(
            InlineKeyboardButton("✅ Yes, Transfer", callback_data="tr_confirm_yes"),
            InlineKeyboardButton("❌ Cancel", callback_data="tr_confirm_no"),
        )
        send_clean(uid, get_extra_texts()["transfer_confirm"].replace("{target}", esc_html(disp)), reply_markup=m)

    bot.message_handlers.insert(0, bot._build_handler_dict(
        _transfer_text_handler,
        content_types=["text"],
        func=lambda m: m.chat.type == "private" and not (m.text or "").startswith("/")
        and get_user_state(m.chat.id).get("step") == "WAITING_TRANSFER_USERNAME",
    ))

    # ---------- Callback buttons ----------
    OUR_CBS = {"start_rejoin_menu", "start_transfer_menu", "rejoin_check_now", "tr_start_now", "tr_confirm_yes", "tr_confirm_no"}

    def _our_cb_handler(call):
        data = call.data or ""
        chat_id = call.message.chat.id
        uid = call.from_user.id
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        if blocked(uid, getattr(call.from_user, "username", None)):
            return
        tx = get_extra_texts()
        if data == "start_rejoin_menu":
            start_rejoin_flow(uid)
        elif data == "start_transfer_menu":
            start_transfer_flow(uid)
        elif data == "rejoin_check_now":
            threading.Thread(target=run_rejoin_check, args=(chat_id, uid), daemon=True).start()
        elif data.startswith("rj_do_"):
            cid, ch_s = data[6:].rsplit("_", 1)
            threading.Thread(target=handle_rejoin_do, args=(chat_id, uid, cid, int(ch_s)), daemon=True).start()
        elif data.startswith("rj_req_"):
            cid, ch_s = data[7:].rsplit("_", 1)
            threading.Thread(target=handle_banned_req, args=(chat_id, uid, cid, int(ch_s)), daemon=True).start()
        elif data == "tr_start_now":
            if not is_transfer_enabled() or user_has_transfer_lock(uid):
                send_clean(uid, tx["transfer_locked"])
                return
            set_user_state(uid, "WAITING_TRANSFER_USERNAME")
            threading.Timer(get_transfer_timeout_minutes() * 60, auto_erase_transfer, args=(uid,)).start()
            send_clean(uid, tx["transfer_ask_user"])
        elif data == "tr_confirm_no":
            clear_user_state(uid)
            pending_transfers_col.delete_many({"from_user_id": uid, "status": "WAITING_TARGET_START"})
            send_clean(uid, "❌ <b>Transfer cancelled.</b> No changes were made.")
        elif data == "tr_confirm_yes":
            st = get_user_state(uid)
            clean_u = (st or {}).get("order_id") or ""
            raw_t = (st or {}).get("amount_key") or ""
            t_uid = int(raw_t) if raw_t.isdigit() else None
            clear_user_state(uid)
            if not t_uid and clean_u:
                uf = users_col.find_one({"username": {"$regex": "^" + re.escape(clean_u) + "$", "$options": "i"}}, {"user_id": 1})
                if uf and uf.get("user_id"):
                    t_uid = int(uf["user_id"])
            if not t_uid:
                exp_dt = datetime.now(timezone.utc) + timedelta(minutes=get_transfer_timeout_minutes())
                pending_transfers_col.update_one(
                    {"from_user_id": uid, "to_username": clean_u, "status": "WAITING_TARGET_START"},
                    {"$set": {"from_user_id": uid, "to_username": clean_u, "status": "WAITING_TARGET_START",
                              "created_at": get_ist_time(), "expires_at_dt": exp_dt}},
                    upsert=True)
                bot_u = g.get("BOT_USERNAME")
                if not bot_u or bot_u == "your_bot":
                    try:
                        bot_u = bot.get_me().username
                    except Exception:
                        bot_u = ""
                tr_link = f"https://t.me/{bot_u}?start=tr_{uid}" if bot_u else ""
                ml = InlineKeyboardMarkup().row(InlineKeyboardButton("🔗 Open Bot Link", url=tr_link)) if tr_link else None
                send_clean(uid, tx["transfer_wait_start"].replace("{link}", esc_html(tr_link)), reply_markup=ml)
                return
            ok, msg = execute_data_transfer(uid, t_uid, clean_u)
            if not ok:
                send_clean(uid, f"⚠️ <b>Transfer could not be completed:</b> {esc_html(msg)}")

    bot.callback_query_handlers.insert(0, bot._build_handler_dict(
        _our_cb_handler,
        func=lambda c: (c.data in OUR_CBS) or str(c.data or "").startswith(("rj_do_", "rj_req_")),
    ))

    # ---------- Join request: Re-Join की approval ----------
    if bot.chat_join_request_handlers:
        _orig_jr = bot.chat_join_request_handlers[0]["function"]

        def _wrapped_jr(message):
            chat_id = message.chat.id
            uid = message.from_user.id
            now_str = get_ist_time()

            assigned = banned_requests_col.find_one({"user_id": uid, "assigned_channel_id": chat_id, "status": "ASSIGNED"})
            if assigned:
                try:
                    bot.approve_chat_join_request(chat_id, uid)
                    banned_requests_col.update_one({"_id": assigned["_id"]}, {"$set": {"status": "JOINED", "joined_at": now_str}})
                    channel_logs_col.insert_one({
                        "user_id": uid, "first_name": message.from_user.first_name,
                        "username": message.from_user.username or "None",
                        "course_id": assigned.get("course_id", ""),
                        "channel_name": assigned.get("assigned_channel_name") or message.chat.title or "Channel",
                        "status": "REPLACED_APPROVED", "date": now_str,
                    })
                    send_request_received(uid, assigned.get("assigned_link") or "", name=assigned.get("assigned_channel_name"))
                except Exception:
                    pass
                return

            evs = list(member_events_col.find({"user_id": uid, "chat_id": chat_id}).sort("ts", 1))
            if not (evs and evs[-1].get("event") == "left"):
                return _orig_jr(message)

            # यह यूज़र पहले channel छोड़ चुका है: खरीद जाँचें
            cid_rj = None
            for c in courses_col.find({"$or": [{"channel_id": chat_id}, {"channel_ids": chat_id}]},
                                      {"course_id": 1, "secret_text": 1}):
                if purchases_col.find_one({"user_id": uid,
                                           "item_info": {"$regex": "^" + re.escape(c["course_id"]) + r" \|"}}):
                    cid_rj = c
                    break
            if cid_rj is None:
                return _orig_jr(message)

            if not is_rejoin_enabled() or has_used_rejoin(uid, chat_id):
                try:
                    bot.decline_chat_join_request(chat_id, uid)
                except Exception:
                    pass
                m_ex = InlineKeyboardMarkup()
                if g.get("CHAT_LINK"):
                    m_ex.row(InlineKeyboardButton("💬 Contact Admin", url=g["CHAT_LINK"]))
                send_clean(uid, get_extra_texts()["rejoin_limit"], reply_markup=m_ex if m_ex.keyboard else None)
                return

            try:
                bot.approve_chat_join_request(chat_id, uid)
            except Exception:
                return
            # one-time limit approve के बाद ही consume होता है
            rejoin_usage_col.update_one(
                {"user_id": uid, "channel_id": int(chat_id)},
                {"$set": {"used": True, "used_at": now_str}},
                upsert=True)
            send_request_received(uid, extract_invite_link(cid_rj.get("secret_text", "")))

        bot.chat_join_request_handlers[0]["function"] = _wrapped_jr

    # ---------- Dashboard: settings के API ----------
    _orig_sys_settings = app.view_functions["api_system_settings"]

    def _wrapped_sys_settings():
        resp = _orig_sys_settings()
        if request.method == "POST":
            d = request.json or {}
            upd = {}
            if "enable_rejoin" in d:
                upd["enable_rejoin"] = bool(d["enable_rejoin"])
            if "enable_data_transfer" in d:
                upd["enable_data_transfer"] = bool(d["enable_data_transfer"])
            if upd:
                settings_col.update_one({"_id": "system_settings"}, {"$set": upd}, upsert=True)
                invalidate_cache("system_settings")
            return resp
        data = resp.get_json()
        cfg = get_cached_setting("system_settings") or {}
        data["enable_rejoin"] = bool(cfg.get("enable_rejoin", True))
        data["enable_data_transfer"] = bool(cfg.get("enable_data_transfer", True))
        return jsonify(data)

    app.view_functions["api_system_settings"] = _wrapped_sys_settings

    from flask import request, jsonify

    @app.route("/dashboard/api/extra-texts", methods=["GET", "POST"])
    @require_auth
    def api_extra_texts():
        if request.method == "POST":
            d = request.json or {}
            if d.get("reset"):
                settings_col.delete_one({"_id": "extra_features_texts"})
                invalidate_cache("extra_features_texts")
                return jsonify({"status": "success"})
            upd = {"updated_at": get_ist_time()}
            for k in DEFAULT_TEXTS:
                if k in d:
                    upd[k] = str(d.get(k) or "")[:2000]
            settings_col.update_one({"_id": "extra_features_texts"}, {"$set": upd}, upsert=True)
            invalidate_cache("extra_features_texts")
            return jsonify({"status": "success"})
        return jsonify(get_extra_texts())

    @app.route("/dashboard/api/banned-requests")
    @require_auth
    def api_banned_requests():
        out = []
        for r in banned_requests_col.find().sort("created_ts", -1).limit(200):
            out.append({
                "req_id": r.get("req_id"), "user_id": r.get("user_id"), "username": r.get("username", ""),
                "course_id": r.get("course_id", ""), "channel_name": r.get("channel_name", ""),
                "status": r.get("status", "WAITING"), "created_at": r.get("created_at", ""),
                "assigned_channel_name": r.get("assigned_channel_name", ""),
            })
        return jsonify(out)

    @app.route("/dashboard/api/banned-requests/<req_id>/assign", methods=["POST"])
    @require_auth
    def api_assign_banned_request(req_id):
        req = banned_requests_col.find_one({"req_id": req_id})
        if not req:
            return jsonify({"error": "Request not found"}), 404
        raw_ch = str((request.json or {}).get("channel_id", "")).strip()
        if not re.fullmatch(r"-?\d{6,}", raw_ch):
            return jsonify({"error": "Enter valid numeric Channel ID (e.g. -100...)"}), 400
        new_cid = int(raw_ch)
        try:
            new_name = bot.get_chat(new_cid).title or "Replacement Channel"
            new_link = bot.create_chat_invite_link(new_cid, creates_join_request=True).invite_link
        except Exception as e:
            return jsonify({"error": f"Bot must be admin in new channel: {e}"}), 400

        banned_requests_col.update_one({"req_id": req_id}, {"$set": {
            "status": "ASSIGNED", "assigned_channel_id": new_cid, "assigned_channel_name": new_name,
            "assigned_link": new_link, "assigned_at": get_ist_time(),
        }})
        m = InlineKeyboardMarkup().row(InlineKeyboardButton(f"📢 Join · {new_name[:28]}", url=new_link))
        send_clean(
            req["user_id"],
            f"🎉 <b>Replacement Channel Ready!</b>\n\n📺 <b>New Channel:</b> {esc_html(new_name)}\n🔄 <b>Replaced:</b> {esc_html(req.get('channel_name', ''))}\n\nTap below to send a join request for instant approval! ⚡",
            reply_markup=m,
        )
        return jsonify({"status": "success"})

    # ---------- Dashboard HTML में नए हिस्से जोड़ना ----------
    html = g.get("DASHBOARD_HTML", "")
    html = html.replace(
        '["logs", "Channel logs", "check"]]],',
        '["logs", "Channel logs", "check"], ["bannedreqs", "Banned requests", "check"], ["extratexts", "Re-Join & Transfer texts", "check"]]],', 1)
    html = html.replace('logs: "Channel logs",', 'logs: "Channel logs", bannedreqs: "Banned requests", extratexts: "Re-Join & Transfer texts",', 1)
    html = html.replace('logs: "Channel join requests.",',
                        'logs: "Channel join requests.", bannedreqs: "Assign replacement channels for banned channels.", extratexts: "Customize English messages for Re-Join and Data Transfer.",', 1)
    html = html.replace('logs: () => `<div id="list"></div>`,',
                        'logs: () => `<div id="list"></div>`, bannedreqs: () => `<div id="list"></div>`, extratexts: () => `<div id="list"></div>`,', 1)
    html = html.replace('logs: () => api("/dashboard/api/channel-logs"),',
                        'logs: () => api("/dashboard/api/channel-logs"), bannedreqs: () => api("/dashboard/api/banned-requests"), extratexts: () => api("/dashboard/api/extra-texts"),', 1)
    html = html.replace(
        'logs: list => {',
        '''bannedreqs: list => {
    $("#list").innerHTML = list.length ? list.map(x => `<div class="row ${x.status === "WAITING" ? "state-pending" : "state-ok"}">
      <div class="grow"><div class="title">@${esc(x.username || "none")} <span class="mono dim">· ${esc(x.user_id)}</span></div>
        <div class="meta">Banned: ${esc(x.channel_name)} (${esc(x.course_id)}) · ${esc(x.created_at)}</div>
        ${x.assigned_channel_name ? `<div class="meta">Assigned: ${esc(x.assigned_channel_name)}</div>` : ""}</div>
      <div class="right"><span class="pill ${x.status === "WAITING" ? "warn" : "ok"}">${esc(x.status)}</span>
        ${x.status === "WAITING" ? `<div class="price-edit"><input class="price-in" placeholder="-100..." style="width:140px"><button class="btn primary sm" data-act="assign-banned" data-id="${esc(x.req_id)}">Assign</button></div>` : ""}</div></div>`).join("") : empty("No banned channel requests.");
  },
  extratexts: c => {
    const f = (id, lbl, hint) => `<div class="field" style="margin-bottom:12px"><label>${esc(lbl)}</label><textarea id="et-${id}" style="min-height:85px">${esc(c[id] || "")}</textarea>${hint ? `<div class="hint">${esc(hint)}</div>` : ""}</div>`;
    $("#list").innerHTML = `
      <div class="card"><h3>Re-Join Messages</h3><p class="sub-h">HTML tags like &lt;b&gt; and emojis are supported.</p>
        ${f("rejoin_intro", "Re-Join Intro Message")}
        ${f("rejoin_ready", "Re-Join Link Ready", "Use {channel} for channel name")}
        ${f("rejoin_limit", "Re-Join Limit Reached")}
        ${f("rejoin_banned_req", "Banned Channel Request Confirmation", "Use {channel} for channel name")}</div>
      <div class="card"><h3>Data Transfer Messages</h3><p class="sub-h">Shown to users during the transfer flow.</p>
        ${f("transfer_rules", "Transfer Rules (Before Transfer Now)")}
        ${f("transfer_locked", "Transfer Locked Message")}
        ${f("transfer_ask_user", "Ask Target Username")}
        ${f("transfer_confirm", "Confirmation Message (Are you sure?)", "Use {target} for @username")}
        ${f("transfer_wait_start", "Target Not Started Bot (Link Message)", "Use {link} for bot link")}
        ${f("transfer_success_sender", "Success Message (Sender)")}
        ${f("transfer_success_receiver", "Success Message (Receiver)")}</div>
      <div style="display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap">
        <button class="btn ghost" data-act="reset-extra-texts">Reset to default</button>
        <button class="btn primary" data-act="save-extra-texts">Save texts</button></div>`;
  },
  logs: list => {''', 1)
    html = html.replace(
        '"del-admin": async el => {',
        '''"assign-banned": async el => {
    const ch = el.closest(".row").querySelector(".price-in").value.trim();
    if(!ch) return toast("Enter new Channel ID (-100...)", "err");
    await api(`/dashboard/api/banned-requests/${enc(el.dataset.id)}/assign`, {method: "POST", body: {channel_id: ch}});
    toast("Replacement channel assigned"); refresh();
  },
  "save-extra-texts": async () => {
    const keys = ["rejoin_intro","rejoin_ready","rejoin_limit","rejoin_banned_req","transfer_rules","transfer_locked","transfer_ask_user","transfer_confirm","transfer_wait_start","transfer_success_sender","transfer_success_receiver"];
    const body = {};
    keys.forEach(k => { const el = document.getElementById("et-" + k); if(el) body[k] = el.value; });
    await api("/dashboard/api/extra-texts", {method: "POST", body});
    toast("Texts saved"); delete cache.extratexts; loadView(true);
  },
  "reset-extra-texts": async () => {
    const ok = await confirmBox({title: "Reset to default texts?", text: "All Re-Join and Transfer messages will go back to default English.", okText: "Reset"});
    if(!ok) return;
    await api("/dashboard/api/extra-texts", {method: "POST", body: {reset: true}});
    toast("Reset done"); delete cache.extratexts; loadView(true);
  },
  "del-admin": async el => {''', 1)
    html = html.replace(
        '${tgl("protect_content", "Protect course content", "Works right away, no restart needed", c.protect_content)}</div>',
        '${tgl("protect_content", "Protect course content", "Works right away, no restart needed", c.protect_content)}</div>'
        '<div class="card"><h3>Re-Join &amp; Data Transfer</h3><p class="sub-h">Turn Re-Join or Data Transfer ON/OFF for users anytime.</p>'
        '${tgl("enable_rejoin", "Enable Re-Join feature", "Show Re-Join button and allow 1-time re-join", c.enable_rejoin)}'
        '${tgl("enable_data_transfer", "Enable Data Transfer", "Show Transfer Data button and allow 1-time transfer", c.enable_data_transfer)}</div>', 1)
    html = html.replace(
        'first_exact_amount: get("first_exact_amount"),',
        'first_exact_amount: get("first_exact_amount"), enable_rejoin: get("enable_rejoin"), enable_data_transfer: get("enable_data_transfer"),', 1)
    html = _apply_theme(html)
    g["DASHBOARD_HTML"] = html


# ============================================================
# ---------- DASHBOARD THEME (Dark / Black-White, animations, bottom tabs) ----------
# यह हिस्सा सिर्फ़ dashboard की दिखावट बदलता है। बाकी काम वैसा ही रहता है।
# ============================================================
THEME_CSS = r'''
/* ===== Theme + animation layer ===== */
:root[data-theme="light"]{
  --bg:#ffffff; --surface:#f6f6f6; --surface-2:#ededed; --surface-3:#e2e2e2;
  --line:#e4e4e4; --line-2:#d2d2d2;
  --text:#0a0a0a; --muted:#6b6b6b; --dim:#9a9a9a;
  --ok:#15803d; --warn:#b45309; --bad:#b91c1c;
}
html,body{background:var(--bg)}
.topbar,.drawer,.purch{background:var(--bg)}
.btn.primary,.search button,.pill.solid,.drawer .head .logo{color:var(--bg)}
.btn.primary:hover{background:var(--muted)}
:root[data-theme="light"] .btn.primary:hover{background:#2a2a2a}
.search input{background:var(--surface)}
.toast{bottom:100px}
main{padding-bottom:120px}
.drawer{padding-bottom:110px}

/* entrance animation (bouncy) */
@keyframes rise{from{opacity:0;transform:translateY(16px) scale(.97)}to{opacity:1;transform:none}}
main #body>*{animation:rise .55s cubic-bezier(.34,1.56,.64,1) both}
main #body>*:nth-child(2){animation-delay:.05s}
main #body>*:nth-child(3){animation-delay:.1s}
main #body>*:nth-child(4){animation-delay:.15s}
main #body>*:nth-child(n+5){animation-delay:.2s}

/* press / hover bounce */
.btn,.icon-btn,.nav-item,.seg button,.menu button,.stat,.tab,.card,.row,.user{
  transition:transform .2s cubic-bezier(.34,1.56,.64,1),background .15s,border-color .15s,color .15s,opacity .15s,box-shadow .25s}
.btn:active,.icon-btn:active,.nav-item:active,.seg button:active,.menu button:active,.tab:active{transform:scale(.9)}
.stat:hover{transform:translateY(-3px);box-shadow:0 12px 28px rgba(0,0,0,.3)}
.stat:active{transform:scale(.97)}
.card:hover{box-shadow:0 10px 30px rgba(0,0,0,.25)}
.row:hover{transform:translateX(3px)}
.seg button.active{box-shadow:0 2px 8px rgba(0,0,0,.25)}
.btn,.icon-btn,.tab,.stat{position:relative;overflow:hidden}
.ripple{position:absolute;border-radius:50%;background:currentColor;opacity:.18;transform:scale(0);animation:rip .6s ease-out forwards;pointer-events:none}
@keyframes rip{to{transform:scale(2.6);opacity:0}}
.stat .v{font-variant-numeric:tabular-nums}

/* ---------- bottom tab bar (phone + laptop) ---------- */
.tabbar{position:fixed;left:50%;bottom:calc(12px + env(safe-area-inset-bottom));transform:translateX(-50%);
  display:flex;gap:4px;padding:6px;background:var(--surface);opacity:.97;
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  border:1px solid var(--line-2);border-radius:24px;box-shadow:0 14px 40px rgba(0,0,0,.45);
  z-index:22;max-width:calc(100vw - 20px)}
.tab{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-width:60px;padding:8px 10px;
  border:none;background:none;border-radius:18px;color:var(--muted);font-size:11px;letter-spacing:.02em;white-space:nowrap}
.tab svg{width:20px;height:20px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tab:hover{color:var(--text)}
.tab.active{background:var(--text);color:var(--bg);font-weight:600}
.tab.active svg{animation:hop .5s cubic-bezier(.34,1.8,.64,1)}
@keyframes hop{0%{transform:scale(.6)}60%{transform:scale(1.25) translateY(-2px)}100%{transform:none}}
@media (max-width:380px){.tab{min-width:0;padding:8px 7px;font-size:10px}}

/* theme button */
#theme-btn svg{stroke:var(--text)}
#theme-btn:hover svg{transform:rotate(25deg)}
#theme-btn svg{transition:transform .35s cubic-bezier(.34,1.56,.64,1)}
'''

THEME_HTML = r'''<script>
(function(){
  /* ---- theme (Dark / Black & White) ---- */
  const KEY = "store-theme";
  const SUN = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  const MOON = '<svg viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/></svg>';
  const applyTheme = t => {
    document.documentElement.dataset.theme = t;
    const m = document.querySelector('meta[name="theme-color"]');
    if(m) m.content = t === "light" ? "#ffffff" : "#000000";
    const b = document.getElementById("theme-btn");
    if(b){ b.innerHTML = t === "light" ? MOON : SUN; b.title = t === "light" ? "Dark mode" : "Black & white mode"; }
  };
  let saved = "dark";
  try{ saved = localStorage.getItem(KEY) || "dark"; }catch(e){}
  applyTheme(saved);
  const tb = document.getElementById("theme-btn");
  if(tb) tb.onclick = () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    try{ localStorage.setItem(KEY, next); }catch(e){}
    applyTheme(next);
  };

  /* ---- bottom tab bar ---- */
  const ic = p => `<svg viewBox="0 0 24 24">${p}</svg>`;
  const TABS = [
    ["home", "Home", ic('<path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6h-6v6H4a1 1 0 01-1-1z"/>')],
    ["orders", "Orders", ic('<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h4"/>')],
    ["users", "Users", ic('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.4 3.2-5.5 6.5-5.5s5.9 2.1 6.5 5.5M16 4.5a3.5 3.5 0 010 7"/>')],
    ["courses", "Store", ic('<path d="M5 8h14l-1 12H6zM9 8V6a3 3 0 016 0v2"/>')],
    ["settings", "Settings", ic('<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/>')],
  ];
  const bar = document.createElement("nav");
  bar.className = "tabbar";
  bar.id = "tabbar";
  bar.innerHTML = TABS.map(([v, label, icon]) =>
    `<button class="tab" data-view="${v}">${icon}<span>${label}</span></button>`).join("");
  document.body.appendChild(bar);

  const GROUP_SETTINGS = ["settings", "setup", "appupdate"];
  const hn = window.highlightNav;
  if(typeof hn === "function"){
    window.highlightNav = v => {
      hn(v);
      document.querySelectorAll(".tab").forEach(t => {
        const on = t.dataset.view === v || (t.dataset.view === "settings" && GROUP_SETTINGS.includes(v));
        t.classList.toggle("active", on);
      });
    };
  }

  /* ---- click ripple ---- */
  document.addEventListener("pointerdown", e => {
    const el = e.target.closest(".btn,.tab,.stat,.icon-btn");
    if(!el) return;
    const r = el.getBoundingClientRect();
    const d = Math.max(r.width, r.height);
    const s = document.createElement("span");
    s.className = "ripple";
    s.style.width = s.style.height = d + "px";
    s.style.left = (e.clientX - r.left - d / 2) + "px";
    s.style.top = (e.clientY - r.top - d / 2) + "px";
    el.appendChild(s);
    setTimeout(() => s.remove(), 650);
  });

  /* ---- count-up numbers on stat cards ---- */
  const countUp = el => {
    const raw = el.textContent.trim();
    const m = raw.match(/^([₹]?)([\d,]+(?:\.\d+)?)(.*)$/);
    if(!m) return;
    const target = parseFloat(m[2].replace(/,/g, ""));
    const dec = (m[2].split(".")[1] || "").length;
    const t0 = performance.now(), dur = 700;
    const step = t => {
      const k = Math.min(1, (t - t0) / dur);
      const e = 1 - Math.pow(1 - k, 3);
      el.textContent = m[1] + (target * e).toFixed(dec).replace(/\B(?=(\d{3})+(?!\d))/g, ",") + m[3];
      if(k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  const body = document.getElementById("body");
  if(body && window.MutationObserver){
    new MutationObserver(() => {
      body.querySelectorAll(".stat .v:not([data-counted])").forEach(el => {
        el.setAttribute("data-counted", "1");
        countUp(el);
      });
    }).observe(body, {childList: true, subtree: true});
  }
})();
</script>
'''



REDESIGN_CSS = r'''
/* ===== Redesign: sections, hero card, colour accents ===== */
:root,:root[data-theme="dark"]{
  --bg:#05060a; --surface:#0d0f17; --surface-2:#141824; --surface-3:#1c2132;
  --line:#1a1f2e; --line-2:#283047; --text:#f4f6fb; --muted:#8c94a9; --dim:#5b6378;
  --radius:22px;
}
body{background:radial-gradient(900px 500px at 0% -10%,rgba(139,92,246,.14),transparent 60%),radial-gradient(800px 420px at 100% 0%,rgba(245,158,11,.09),transparent 60%),var(--bg);background-attachment:fixed}
:root[data-theme="light"] body{background:var(--bg)}
.topbar{background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
.drawer{background:var(--bg);border-right:1px solid var(--line)}
.drawer .head .logo{background:linear-gradient(135deg,#f59e0b,#ec4899,#8b5cf6);color:#fff}
.card,.stat,.row,.user{background:linear-gradient(180deg,var(--surface-2),var(--surface))}
.card{border-radius:var(--radius)}
.stat{border-radius:20px;border:1px solid var(--line-2)}
.stat .k{letter-spacing:.02em}
.stat .v{font-size:26px}
.seg{border-radius:14px;background:var(--surface)}
.seg button.active{background:var(--surface-3)}
.section-t{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;margin:22px 2px 10px}

/* hero card (home) */
.hero{position:relative;overflow:hidden;border-radius:28px;padding:22px;margin-bottom:6px;color:#fff;
  background:linear-gradient(135deg,#f59e0b 0%,#ec4899 55%,#8b5cf6 100%);box-shadow:0 22px 50px rgba(236,72,153,.28)}
.hero::after{content:"";position:absolute;right:-70px;top:-70px;width:220px;height:220px;border-radius:50%;background:rgba(255,255,255,.14);pointer-events:none}
.hero::before{content:"";position:absolute;right:40px;bottom:-90px;width:160px;height:160px;border-radius:50%;background:rgba(255,255,255,.08);pointer-events:none}
.hero-top{display:flex;justify-content:space-between;align-items:center;font-size:13px;opacity:.92}
.hero-badge{background:rgba(255,255,255,.22);padding:4px 10px;border-radius:999px;font-size:11px;display:flex;align-items:center;gap:6px}
.hero-badge::before{content:"";width:7px;height:7px;border-radius:50%;background:#4ade80;box-shadow:0 0 0 3px rgba(74,222,128,.3)}
.hero-amt{font-size:40px;font-weight:700;letter-spacing:-.02em;margin:10px 0 4px;font-variant-numeric:tabular-nums}
.hero-sub{font-size:12.5px;opacity:.88}
.hero-actions{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap;position:relative;z-index:1}
.hero-btn{border:none;background:#fff;color:#111;padding:10px 16px;border-radius:14px;font-weight:600;font-size:13px;transition:transform .2s cubic-bezier(.34,1.56,.64,1)}
.hero-btn.ghost{background:rgba(255,255,255,.2);color:#fff}
.hero-btn:active{transform:scale(.92)}

/* hub tiles (sections) */
.hub-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin-bottom:12px}
.hub-tile{--c:#8b5cf6;display:flex;align-items:center;gap:14px;text-align:left;padding:16px;border-radius:22px;border:1px solid var(--line-2);
  background:linear-gradient(160deg,color-mix(in srgb,var(--c) 24%,var(--surface)),var(--surface) 75%);color:var(--text);width:100%}
.hub-tile:hover{border-color:var(--c);transform:translateY(-2px)}
.hub-ico{width:46px;height:46px;border-radius:15px;display:grid;place-items:center;background:color-mix(in srgb,var(--c) 26%,transparent);flex:none}
.hub-ico svg{width:22px;height:22px;stroke:var(--c);fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.hub-txt{flex:1;min-width:0}
.hub-txt b{display:block;font-size:15px;font-weight:600}
.hub-txt small{color:var(--muted);font-size:12.5px;line-height:1.35;display:block;margin-top:2px}
.hub-arrow{color:var(--c);font-size:22px;line-height:1}
.hub-hero{--c:#8b5cf6;padding:20px 20px 18px;border-radius:26px;margin-bottom:14px;color:#fff;
  background:linear-gradient(135deg,color-mix(in srgb,var(--c) 70%,#000),color-mix(in srgb,var(--c) 20%,#000));box-shadow:0 18px 40px color-mix(in srgb,var(--c) 25%,transparent)}
.hub-hero h2{margin:0;font-size:20px;font-weight:700}
.hub-hero p{margin:4px 0 0;font-size:13px;opacity:.85}

/* bottom tabs: colour the active pill per section */
.tab.active{background:var(--c,var(--text));color:#fff}
.tab[data-view="orders"]{--c:#f59e0b}
.tab[data-view="users"]{--c:#38bdf8}
.tab[data-view="hub-store"]{--c:#a78bfa}
.tab[data-view="hub-settings"]{--c:#2dd4bf}
.tab[data-view="home"]{--c:#ec4899}
:root[data-theme="light"] .tab.active{color:#fff}
.tabbar{background:color-mix(in srgb,var(--surface) 92%,transparent)}
.stat:hover{border-color:var(--line-2)}

/* ===== App shell: no side panel, soft glow, section strips, explain cards ===== */
#btn-menu,.drawer,.overlay{display:none!important}
body{background:var(--bg)!important}
body::before{content:"";position:fixed;inset:-15%;z-index:-1;pointer-events:none;
  background:
    radial-gradient(38% 34% at 18% 12%,rgba(139,92,246,.20),transparent 70%),
    radial-gradient(32% 28% at 88% 8%,rgba(245,158,11,.12),transparent 70%),
    radial-gradient(42% 38% at 62% 96%,rgba(45,212,191,.09),transparent 70%);
  animation:glow 10s ease-in-out infinite alternate}
@keyframes glow{from{opacity:.5}to{opacity:1}}
:root[data-theme="light"] body::before{opacity:.35}
main{max-width:1100px}
.strip{display:flex;gap:8px;overflow-x:auto;padding:4px 2px 12px;margin:0 -2px 14px;scrollbar-width:none;scroll-snap-type:x proximity}
.strip::-webkit-scrollbar{display:none}
.strip-btn{flex:none;scroll-snap-align:start;padding:9px 15px;border-radius:999px;border:1px solid var(--line-2);background:var(--surface);color:var(--muted);font-size:13px;font-weight:500;transition:transform .2s cubic-bezier(.34,1.56,.64,1),background .15s,color .15s}
.strip-btn:hover{color:var(--text)}
.strip-btn:active{transform:scale(.92)}
.strip-btn.on{background:var(--c,var(--text));border-color:transparent;color:#fff;font-weight:600}
.explain{display:flex;gap:14px;align-items:flex-start;padding:16px 18px;border-radius:20px;margin-bottom:16px;
  background:linear-gradient(135deg,color-mix(in srgb,var(--c,#8b5cf6) 16%,var(--surface)),var(--surface));border:1px solid color-mix(in srgb,var(--c,#8b5cf6) 30%,var(--line-2))}
.ex-ico{width:34px;height:34px;border-radius:12px;flex:none;display:grid;place-items:center;background:var(--c,#8b5cf6);color:#fff;font-weight:700;font-size:15px}
.explain b{display:block;font-size:14.5px;margin-bottom:3px}
.explain p{margin:0;color:var(--muted);font-size:13px;line-height:1.5}
.page-head h1{font-size:22px}

/* ===== v5: clean top bar, account menu sections, orders polish ===== */
#btn-back,#theme-btn,#clock{display:none!important}
.topbar{gap:14px}
.menu{min-width:280px;padding:8px;border-radius:22px;background:var(--surface-2);border:1px solid var(--line-2);box-shadow:0 24px 60px rgba(0,0,0,.55);animation:pop .2s cubic-bezier(.34,1.56,.64,1)}
.menu-sec{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);padding:12px 12px 6px}
.menu button{display:flex;align-items:center;gap:12px;padding:10px 12px;border-radius:14px;font-size:14px;transition:background .15s,transform .2s cubic-bezier(.34,1.56,.64,1)}
.menu button:active{transform:scale(.97)}
.menu .mi{width:32px;height:32px;border-radius:10px;display:grid;place-items:center;background:var(--surface-3);flex:none}
.menu .mi svg{width:16px;height:16px;stroke:var(--text);fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.menu button.danger{color:#fca5a5}
.menu button.danger .mi{background:rgba(248,113,113,.14)}
.menu button.danger .mi svg{stroke:#fca5a5}
.menu .menu-sep{height:1px;background:var(--line);margin:6px 8px}
.seg{display:flex;width:100%}
.seg button{flex:1;text-align:center}
.toolbar{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}
.empty{padding:44px 16px;background:radial-gradient(circle at 50% 0%,rgba(139,92,246,.10),transparent 70%),var(--surface);border-style:solid;border-color:var(--line)}
.row,.user{border-radius:18px}
.user{padding:16px 16px 14px}
.purch{border-radius:14px;border-color:var(--line-2)}
.hub-group-t{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;margin:20px 2px 10px}
'''

REDESIGN_HTML = r'''<script>
(function(){
  const P = {
    home: '<path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6h-6v6H4a1 1 0 01-1-1z"/>',
    orders: '<rect x="5" y="3" width="14" height="18" rx="3"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.4 3.2-5.5 6.5-5.5s5.9 2.1 6.5 5.5M16 4.5a3.5 3.5 0 010 7"/>',
    store: '<path d="M5 8h14l-1 12H6zM9 8V6a3 3 0 016 0v2"/>',
    msg: '<path d="M4 5h16v11H9l-5 4z"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    ban: '<circle cx="12" cy="12" r="8"/><path d="M5.6 5.6l12.8 12.8"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    tag: '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.5"/>',
    book: '<path d="M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2zM4 19V5"/>',
    list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    bell: '<path d="M6 8a6 6 0 0112 0c0 7 3 8 3 8H3s3-1 3-8zM10 20a2 2 0 004 0"/>',
    sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
    cloud: '<path d="M7 18a5 5 0 110-10 6 6 0 0111.5 2A4 4 0 0118 18z"/>',
  };
  const ico = k => `<svg viewBox="0 0 24 24">${P[k]}</svg>`;

  /* ---- sections (hubs) ---- */
  const HUBS = {
    "hub-store": {title: "Store", sub: "Courses, offers, channels and what customers see.", color: "#a78bfa", icon: "store", items: [
      ["courses", "Courses", "Packs and batches — view or remove", "book"],
      ["offers", "Offers", "Create discount links for customers", "tag"],
      ["delivery", "Post-purchase message", "Text and buttons after payment", "check"],
      ["logs", "Channel logs", "Join requests from channels", "list"],
      ["menu", "Menu & live feed", "Bot bottom buttons and public purchase feed", "bell"],
    ]},
    "hub-messages": {title: "Messages", sub: "Broadcasts, bank SMS and automatic texts.", color: "#f472b6", icon: "msg", items: [
      ["broadcast", "Broadcast", "Send a message to all users", "bell"],
      ["sms", "SMS pool & trigger", "Bank SMS pool and manual payment trigger", "cloud"],
      ["extratexts", "Re-Join & Transfer texts", "Edit the English texts for these flows", "msg"],
    ]},
    "hub-settings": {title: "Settings", sub: "Bot setup, behaviour and app updates.", color: "#2dd4bf", icon: "gear", items: [
      ["setup", "Bot setup", "MongoDB, bot token, IDs, payment details", "sliders"],
      ["settings", "Bot settings", "Maintenance, auto-clean, Re-Join and Transfer on/off", "gear"],
      ["appupdate", "App update", "Check the phone app's latest version", "cloud"],
    ]},
  };
  const HUB_TILES = {
    orders: {label: "Orders", sub: "Approve or cancel payments", color: "#f59e0b", icon: "orders"},
    users: {label: "Users", sub: "Users and the courses they bought", color: "#38bdf8", icon: "users"},
    "hub-store": {label: "Store", sub: "Courses, offers, channels", color: "#a78bfa", icon: "store"},
    "hub-messages": {label: "Messages", sub: "Broadcast, SMS, automatic texts", color: "#f472b6", icon: "msg"},
    "hub-settings": {label: "Settings", sub: "Bot setup and updates", color: "#2dd4bf", icon: "gear"},
    bans: {label: "Ban list", sub: "Block users by ID or @username", color: "#f87171", icon: "ban"},
  };
  const tile = (v, t) => `<button class="hub-tile" data-view="${v}" style="--c:${t.color}">
      <span class="hub-ico">${ico(t.icon)}</span>
      <span class="hub-txt"><b>${t.label}</b><small>${t.sub}</small></span>
      <span class="hub-arrow">›</span></button>`;

  const hubPage = key => {
    const h = HUBS[key];
    return `<div class="hub-hero" style="--c:${h.color}"><h2>${h.title}</h2><p>${h.sub}</p></div>
      <div class="hub-grid">${h.items.map(([v, label, sub, icn]) =>
        tile(v, {label, sub, color: h.color, icon: icn})).join("")}</div>`;
  };

  Object.keys(HUBS).forEach(key => {
    TITLES[key] = HUBS[key].title;
    SUBS[key] = HUBS[key].sub;
    SHELL[key] = () => hubPage(key);
    FETCH[key] = () => Promise.resolve({});
    RENDER[key] = () => {};
  });

  /* ---- home ---- */
  SHELL.home = () => `
    <div class="hero">
      <div class="hero-top"><span>Today's earnings</span><span class="hero-badge">Live</span></div>
      <div class="hero-amt" id="hero-amt">₹0</div>
      <div class="hero-sub" id="hero-sub">Loading…</div>
      <div class="hero-actions">
        <button class="hero-btn" data-view="orders">Check orders</button>
        <button class="hero-btn ghost" data-view="broadcast">Broadcast</button>
      </div>
    </div>
    <div class="section-t">Sections</div>
    <div class="hub-grid">
      ${tile("orders", HUB_TILES.orders)}
      ${tile("users", HUB_TILES.users)}
      ${tile("hub-store", HUB_TILES["hub-store"])}
      ${tile("hub-messages", HUB_TILES["hub-messages"])}
      ${tile("hub-settings", HUB_TILES["hub-settings"])}
      ${tile("bans", HUB_TILES.bans)}
    </div>
    <div class="section-t">Live</div>
    <div id="load-card"></div>
    <div id="list"></div>`;
  const rHome = RENDER.home;
  RENDER.home = d => {
    rHome(d);
    const a = document.getElementById("hero-amt");
    if(a) a.textContent = money(d.today_amount);
    const s = document.getElementById("hero-sub");
    if(s) s.textContent = "Total sales " + money(d.completed_total) + " · Pending " + (d.active_pending ?? 0);
  };
  TITLES.home = "Dashboard";
  SUBS.home = "Everything in one place. Tap a section below.";

  /* ---- drawer: grouped as sections ---- */
  window.buildNav = function(){
    const groups = [
      ["Home", [["home", "Dashboard"]]],
      ["Accounts", [["orders", "Orders"], ["users", "Users & purchases"], ["bans", "Ban list"], ["bannedreqs", "Banned channel requests"]]],
      ["Store", [["courses", "Courses"], ["offers", "Offers"], ["delivery", "Post-purchase message"], ["logs", "Channel logs"], ["menu", "Menu & live feed"]]],
      ["Messages", [["broadcast", "Broadcast"], ["sms", "SMS pool & trigger"], ["extratexts", "Re-Join & Transfer texts"]]],
      ["Settings", [["setup", "Bot setup"], ["settings", "Bot settings"], ["appupdate", "App update"]]],
    ];
    $("#nav").innerHTML = groups.map(([g, items]) =>
      `<div class="nav-title">${g}</div>` + items.map(([k, label]) =>
        `<button class="nav-item" data-view="${k}">${label}</button>`).join("")).join("");
  };
  buildNav();

  /* ---- bottom tabs ---- */
  const old = document.getElementById("tabbar");
  if(old) old.remove();
  const TABS = [
    ["home", "Home", ico("home")],
    ["orders", "Orders", ico("orders")],
    ["hub-store", "Store", ico("store")],
    ["hub-messages", "Messages", ico("msg")],
    ["hub-settings", "Settings", ico("gear")],
  ];
  const bar = document.createElement("nav");
  bar.className = "tabbar"; bar.id = "tabbar";
  bar.innerHTML = TABS.map(([v, label, i]) => `<button class="tab" data-view="${v}">${i}<span>${label}</span></button>`).join("");
  document.body.appendChild(bar);

  const GROUP = {
    home: "home", orders: "orders", bans: "orders", bannedreqs: "orders", users: "orders",
    "hub-store": "hub-store", courses: "hub-store", offers: "hub-store", delivery: "hub-store", logs: "hub-store", menu: "hub-store",
    "hub-messages": "hub-store", broadcast: "hub-store", sms: "hub-store", extratexts: "hub-store",
    "hub-settings": "hub-settings", setup: "hub-settings", settings: "hub-settings", appupdate: "hub-settings",
  };
  const prev = window.highlightNav;
  window.highlightNav = v => {
    prev(v);
    const g = GROUP[v];
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.view === g));
  };
  /* ---- feature tabs inside each section + explanation card on every feature ---- */
  const SECTION = {
    orders: [["orders", "Orders"], ["users", "Users & purchases"], ["bans", "Ban list"], ["bannedreqs", "Banned channels"]],
    "hub-store": [["courses", "Courses"], ["offers", "Offers"], ["delivery", "Post-purchase msg"], ["logs", "Channel logs"], ["menu", "Menu & live feed"]],
    "hub-messages": [["broadcast", "Broadcast"], ["sms", "SMS pool & trigger"], ["extratexts", "Re-Join & Transfer texts"]],
    "hub-settings": [["setup", "Bot setup"], ["settings", "Bot settings"], ["appupdate", "App update"]],
  };
  const SECTION_OF = {};
  Object.keys(SECTION).forEach(k => SECTION[k].forEach(([v]) => SECTION_OF[v] = k));

  const EXPLAIN = {
    home: ["Dashboard", "आज की कमाई, pending payments और सभी sections एक जगह। नीचे के टैब से कहीं भी जाएँ।"],
    orders: ["Orders", "हर payment request यहाँ आती है। Pending order को Approve या Cancel करें। ऊपर के filter से status के हिसाब से देखें।"],
    users: ["Users & purchases", "हर user और उसने कौन सा course खरीदा। ऊपर search bar में ID या @username डालकर किसी को भी ढूँढें।"],
    bans: ["Ban list", "जिन users को block किया है। समय सेट करके या हमेशा के लिए ban करें।"],
    bannedreqs: ["Banned channel requests", "जब कोई channel ban हो जाता है, तो user को नया replacement channel यहाँ से assign करें।"],
    courses: ["Courses", "सारे packs और batches। किसी pack को देखें या हटाएँ।"],
    offers: ["Offers", "Discount link बनाएँ: कितना % छूट, कितने लोग, हर user कितनी बार, और कितने घंटे valid।"],
    delivery: ["Post-purchase message", "Payment होने के तुरंत बाद customer को जो text और buttons दिखते हैं, वो यहाँ बदलें।"],
    logs: ["Channel logs", "Channels में आए join requests का रिकॉर्ड।"],
    menu: ["Menu & live feed", "Bot के नीचे वाले बटन और public में दिखने वाला live purchase feed सेट करें।"],
    broadcast: ["Broadcast", "सभी users को एक साथ message भेजें। भेजा हुआ message बाद में हटा भी सकते हैं।"],
    sms: ["SMS pool & trigger", "Bank SMS का pool देखें और payment को manually trigger करें।"],
    extratexts: ["Re-Join & Transfer texts", "Re-Join और Data Transfer के English messages यहाँ से बदलें।"],
    setup: ["Bot setup", "MongoDB, bot token, IDs और payment details। Save करने पर bot restart होता है, इसलिए सोच-समझकर बदलें।"],
    settings: ["Bot settings", "Maintenance mode, auto-clean, और Re-Join या Transfer को ON/OFF करें। ये बदलाव तुरंत लागू होते हैं।"],
    appupdate: ["App update", "Phone app का नया version GitHub से check करें और install करें।"],
  };

  Object.keys(SHELL).forEach(k => {
    if(k.startsWith("hub-") || k === "home") return;
    const orig = SHELL[k];
    SHELL[k] = () => {
      const ex = EXPLAIN[k];
      const card = ex ? `<div class="explain" style="--c:${(HUBS[SECTION_OF[k]] || {}).color || "#8b5cf6"}"><div class="ex-ico">i</div><div><b>${ex[0]}</b><p>${ex[1]}</p></div></div>` : "";
      const sec = SECTION_OF[k];
      const strip = sec ? `<div class="strip" style="--c:${HUBS[sec].color}">${SECTION[sec].map(([v, l]) =>
        `<button class="strip-btn ${v === k ? "on" : ""}" data-view="${v}">${l}</button>`).join("")}</div>` : "";
      return strip + card + orig();
    };
  });
  // section pages get an explain card too (hub keeps its own header)
  const HUB_COLOR_FIX = {"hub-store": "#a78bfa", "hub-messages": "#f472b6", "hub-settings": "#2dd4bf"};
  Object.keys(HUB_COLOR_FIX).forEach(k => { HUBS[k].color = HUB_COLOR_FIX[k]; });

  /* ---- hub pages: sub-sections inside each section ---- */
  const GROUPS = {
    "hub-store": [["Products", ["courses", "offers"]], ["Customers", ["delivery", "logs"]], ["Live", ["menu"]]],
    "hub-messages": [["Send", ["broadcast"]], ["Payments & automatic texts", ["sms", "extratexts"]]],
    "hub-settings": [["Bot", ["setup", "settings"]], ["App", ["appupdate"]]],
  };
  Object.keys(GROUPS).forEach(key => {
    SHELL[key] = () => {
      const h = HUBS[key];
      const info = {};
      h.items.forEach(([v, label, sub, icn]) => { info[v] = {label, sub, icn}; });
      return `<div class="hub-hero" style="--c:${h.color}"><h2>${h.title}</h2><p>${h.sub}</p></div>` +
        GROUPS[key].map(([g, vs]) => `<div class="hub-group-t">${g}</div><div class="hub-grid">` +
          vs.map(v => tile(v, {label: info[v].label, sub: info[v].sub, color: h.color, icon: info[v].icn})).join("") +
          `</div>`).join("");
    };
  });

  /* ---- account menu: 3 clean sections ---- */
  const MI = {
    sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
    refresh: '<path d="M20 11a8 8 0 10-2.3 5.7M20 4v7h-7"/>',
    users: P.users,
    cloud: P.cloud,
    code: '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M14 5l-4 14"/>',
    logout: '<path d="M14 4h4a2 2 0 012 2v12a2 2 0 01-2 2h-4M10 8l-4 4 4 4M6 12h11"/>',
    moon: '<path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/>',
  };
  const mi = k => `<span class="mi"><svg viewBox="0 0 24 24">${MI[k]}</svg></span>`;
  const mrow = (act, label, k, cls = "") => `<button data-act="${act}" class="${cls}">${mi(k)}${label}</button>`;
  const pm = document.getElementById("profile-menu");
  if(pm){
    pm.innerHTML = `
      <div class="menu-sec">Account</div>
      ${mrow("open-setup", "Bot setup", "sliders")}
      ${mrow("refresh", "Refresh", "refresh")}
      ${mrow("open-admins", "Admins", "users")}
      <div class="menu-sec">Maintenance</div>
      ${mrow("open-appupdate", "App update", "cloud")}
      ${mrow("update-code", "Update code", "code")}
      <div class="menu-sec">Appearance</div>
      <button id="menu-theme">${mi("moon")}Dark / Black &amp; white</button>
      <div class="menu-sep"></div>
      ${mrow("logout", "Log out", "logout", "danger")}`;
    const mt = document.getElementById("menu-theme");
    if(mt) mt.onclick = () => { const t = document.getElementById("theme-btn"); if(t) t.click(); };
  }

  highlightNav(view);
})();
</script>
'''


def _apply_theme(html):
    """Dashboard को नया लुक देता है: dark/black-white थीम, sections, hero card, bottom tabs, animations।"""
    if "</style>" in html:
        html = html.replace("</style>", THEME_CSS + REDESIGN_CSS + "\n</style>", 1)
    html = html.replace(
        '<div class="mono dim" id="clock"></div>',
        '<button class="icon-btn" id="theme-btn" aria-label="Change theme"></button>\n  <div class="mono dim" id="clock"></div>', 1)
    if "</body>" in html:
        html = html.replace("</body>", THEME_HTML + REDESIGN_HTML + "\n</body>", 1)
    return html
