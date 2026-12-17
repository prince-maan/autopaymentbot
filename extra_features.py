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

    flow_replace = g["flow_replace"]
    flow_wait = g["flow_wait"]

    def send_clean(chat_id, text, reply_markup=None, msg_type="general"):
        """Re-Join / Transfer का हर नया मैसेज आए तो पिछला flow मैसेज अपने-आप हटता है"""
        try:
            m = bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML", msg_type=msg_type)
        except Exception:
            m = bot.send_message(chat_id, re.sub(r"<[^>]*>", "", text), reply_markup=reply_markup, msg_type=msg_type)
        try: flow_replace(chat_id, getattr(m, "message_id", None))
        except Exception: pass
        return m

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
        flow_wait(chat_id)
        info = inspect_user_channels(user_id)
        lines = ["📋 <b>Your Channel Status</b>\n"]
        if info["joined"]:
            lines.append("✅ <b>Active / Joined:</b>\n" + "\n".join(f"   • {esc_html(x['channel_name'])}" for x in info["joined"]))
        if info["not_joined"]:
            lines.append("\n⏳ <b>Not joined yet</b> (use the link from the purchase message):\n" +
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
        flow_wait(chat_id)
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
            _sent = orig_send_message(user_id, text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
            flow_replace(user_id, _sent.message_id)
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
                            send_clean(pend["from_user_id"], f"⚠️ <b>Transfer failed:</b> {esc_html(why)}")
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

    def _bm_buttons(lst):
        out = []
        for b in (lst or [])[:8]:
            t = str(b.get("text", "")).strip()[:64]
            u = str(b.get("url", "")).strip()
            if not t: continue
            if not (u.lower() == "close" or u.startswith("http")):
                raise ValueError(f"Button '{t}': link must start with https:// (or close)")
            out.append({"text": t, "url": u, "style": str(b.get("style", "")).lower()})
        return out

    def _bm_photo(v):
        v = str(v or "").strip()
        if v and not v.startswith("http"):
            raise ValueError("Photo link must start with https:// (or leave empty)")
        return v[:500]

    @app.route("/dashboard/api/bot-msgs", methods=["GET", "POST"])
    @require_auth
    def api_bot_msgs():
        if request.method == "GET":
            return jsonify({"qr": g["get_qr_cfg"](), "success": g["get_success_cfg"]()})
        d = request.json or {}
        if d.get("reset"):
            settings_col.delete_one({"_id": "qr_msg_cfg"}); g["invalidate_cache"]("qr_msg_cfg")
            settings_col.delete_one({"_id": "success_msg_cfg"}); g["invalidate_cache"]("success_msg_cfg")
            return jsonify({"status": "success"})
        try:
            q = d.get("qr") or {}
            qr_cfg = {
                "text": str(q.get("text", ""))[:1500],
                "chat_label": str(q.get("chat_label", "")).strip()[:64],
                "chat_enabled": bool(q.get("chat_enabled", True)),
                "cancel_label": str(q.get("cancel_label", "")).strip()[:64],
                "buttons": _bm_buttons(q.get("buttons")),
                "updated_at": get_ist_time(),
            }
            sc = d.get("success") or {}
            def _btn(x, default):
                x = x or {}
                return {"text": str(x.get("text", "")).strip()[:64] or default,
                        "style": str(x.get("style", "")).lower(), "enabled": bool(x.get("enabled", True))}
            succ = {
                "header": str(sc.get("header", ""))[:1000],
                "between": str(sc.get("between", ""))[:2000],
                "text": str(sc.get("between", ""))[:2000],
                "body": str(sc.get("body", ""))[:1000],
                "photo": _bm_photo(sc.get("photo")),
                "main_btn": _btn(sc.get("main_btn"), "📢 Send Request"),
                "buttons": _bm_buttons(sc.get("buttons")),
                "received_text": str(sc.get("received_text", ""))[:1000],
                "received_photo": _bm_photo(sc.get("received_photo")),
                "received_btn": _btn(sc.get("received_btn"), "📺 Open Channel"),
                "received_buttons": _bm_buttons(sc.get("received_buttons")),
                "updated_at": get_ist_time(),
            }
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        settings_col.update_one({"_id": "qr_msg_cfg"}, {"$set": qr_cfg}, upsert=True)
        g["invalidate_cache"]("qr_msg_cfg")
        settings_col.update_one({"_id": "success_msg_cfg"}, {"$set": succ}, upsert=True)
        g["invalidate_cache"]("success_msg_cfg")
        return jsonify({"status": "success"})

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
    RENDER_BM = BM_RENDER_JS
    ACTIONS_BM = BM_ACTIONS_JS

    # ---------- Dashboard: "Bot messages" tab ----------
    html = html.replace('["delivery", "Post-purchase message", "check"],',
        '["delivery", "Post-purchase message", "check"], ["botmsgs", "Bot messages", "check"],', 1)
    html = html.replace('delivery: "Post-purchase message",',
        'delivery: "Post-purchase message", botmsgs: "Bot messages",', 1)
    html = html.replace('delivery: "Text and buttons shown right after a payment.",',
        'delivery: "Text and buttons shown right after a payment.", botmsgs: "Every message the customer gets, in order. Edit text, buttons and photos here.",', 1)
    html = html.replace('delivery: () => `<div id="list"></div>`,',
        'delivery: () => `<div id="list"></div>`, botmsgs: () => `<div id="list"></div>`,', 1)
    html = html.replace('delivery: () => api("/dashboard/api/success-msg"),',
        'delivery: () => api("/dashboard/api/success-msg"), botmsgs: () => api("/dashboard/api/bot-msgs"),', 1)
    html = html.replace('  delivery: c => {', RENDER_BM + '  delivery: c => {', 1)
    html = html.replace('"del-admin": async el => {', ACTIONS_BM + '"del-admin": async el => {', 1)
    g["DASHBOARD_HTML"] = html


# Dashboard JS for the 'Bot messages' tab (kept as plain strings)
BM_RENDER_JS = '  botmsgs: c => {\n    const bmRow = b => `<div class="bm-btn-row" style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr) auto;gap:8px;margin-bottom:8px">\n      <input class="bm-bt" placeholder="Button name" value="${esc(b.text || "")}">\n      <input class="bm-bu" placeholder="https://... or close" value="${esc(b.url || "")}">\n      <button class="btn danger sm" data-act="bm-del-btn">X</button></div>`;\n    const btns = (step, arr) => `<div class="label-s" style="margin-top:14px">Extra buttons</div>\n      <div id="bm-${step}-btns">${(arr || []).map(bmRow).join("")}</div>\n      <button class="btn sm" data-act="bm-add-btn" data-step="${step}">+ Add button</button>`;\n    const f = (id, lbl, val, hint, multi) => `<div class="field" style="margin-bottom:12px"><label>${esc(lbl)}</label>\n      ${multi ? `<textarea id="${id}" style="min-height:95px">${esc(val || "")}</textarea>` : `<input id="${id}" value="${esc(val || "")}">`}\n      ${hint ? `<div class="hint">${esc(hint)}</div>` : ""}</div>`;\n    const tg = (id, lbl, on) => `<label class="toggle-row"><span class="lbl">${esc(lbl)}</span><input type="checkbox" id="${id}" ${on ? "checked" : ""}></label>`;\n    const q = c.qr, s = c.success;\n    $("#list").innerHTML = `\n      <div class="card"><div class="label-s">Step 1 · Customer taps Buy</div><h3>1. UPI QR message</h3>\n        <p class="sub-h">The QR image is generated automatically. The text below is sent with it. This message is removed as soon as payment is done.</p>\n        ${f("bm-qr-text", "Text under QR", q.text, "Placeholders: {user} {order} {amount} {minutes}", true)}\n        ${f("bm-qr-chat", "Chat button name", q.chat_label)}\n        ${tg("bm-qr-chat-on", "Show Chat with Me button", q.chat_enabled)}\n        ${f("bm-qr-cancel", "Cancel button name", q.cancel_label)}\n        ${btns("qr", q.buttons)}</div>\n      <div class="card"><div class="label-s">Step 2 · Payment verified</div><h3>2. Payment Done message</h3>\n        <p class="sub-h">The customer sees this message after payment.</p>\n        ${f("bm-pay-header", "Heading", s.header)}\n        ${f("bm-pay-between", "Extra text (optional)", s.between, "", true)}\n        ${f("bm-pay-body", "Instruction text", s.body, "", true)}\n        ${f("bm-pay-photo", "Photo link (optional)", s.photo, "https:// link to an image. Empty = no photo")}\n        ${f("bm-pay-btn", "Channel button name", s.main_btn && s.main_btn.text)}\n        ${tg("bm-pay-btn-on", "Show channel button", !(s.main_btn && s.main_btn.enabled === false))}\n        ${btns("pay", s.buttons)}</div>\n      <div class="card"><div class="label-s">Step 3 · After join request</div><h3>3. Request received message</h3>\n        <p class="sub-h">Sent after the join request from the customer is approved.</p>\n        ${f("bm-rcv-text", "Text", s.received_text, "", true)}\n        ${f("bm-rcv-photo", "Photo link (optional)", s.received_photo, "https:// link to an image. Empty = no photo")}\n        ${f("bm-rcv-btn", "Open channel button name", s.received_btn && s.received_btn.text)}\n        ${btns("rcv", s.received_buttons)}</div>\n      <div style="display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;margin-bottom:24px">\n        <button class="btn ghost" data-act="bm-reset">Reset to default</button>\n        <button class="btn primary" data-act="bm-save">Save messages</button></div>`;\n  },\n'
BM_ACTIONS_JS = '  "bm-add-btn": el => {\n    const box = document.getElementById("bm-" + el.dataset.step + "-btns");\n    if(box) box.insertAdjacentHTML("beforeend", `<div class="bm-btn-row" style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr) auto;gap:8px;margin-bottom:8px"><input class="bm-bt" placeholder="Button name"><input class="bm-bu" placeholder="https://... or close"><button class="btn danger sm" data-act="bm-del-btn">X</button></div>`);\n  },\n  "bm-del-btn": el => { el.closest(".bm-btn-row").remove(); },\n  "bm-save": async () => {\n    const v = id => { const e = document.getElementById(id); return e ? e.value : ""; };\n    const on = id => { const e = document.getElementById(id); return e ? e.checked : true; };\n    const readBtns = step => [...document.querySelectorAll(`#bm-${step}-btns .bm-btn-row`)].map(r => ({text: r.querySelector(".bm-bt").value, url: r.querySelector(".bm-bu").value}));\n    const body = {\n      qr: {text: v("bm-qr-text"), chat_label: v("bm-qr-chat"), chat_enabled: on("bm-qr-chat-on"), cancel_label: v("bm-qr-cancel"), buttons: readBtns("qr")},\n      success: {header: v("bm-pay-header"), between: v("bm-pay-between"), body: v("bm-pay-body"), photo: v("bm-pay-photo"),\n        main_btn: {text: v("bm-pay-btn"), enabled: on("bm-pay-btn-on")}, buttons: readBtns("pay"),\n        received_text: v("bm-rcv-text"), received_photo: v("bm-rcv-photo"), received_btn: {text: v("bm-rcv-btn"), enabled: true}, received_buttons: readBtns("rcv")},\n    };\n    await api("/dashboard/api/bot-msgs", {method: "POST", body});\n    toast("Messages saved"); delete cache.botmsgs; loadView(true);\n  },\n  "bm-reset": async () => {\n    const ok = await confirmBox({title: "Reset bot messages?", text: "All messages go back to the default text and buttons.", okText: "Reset"});\n    if(!ok) return;\n    await api("/dashboard/api/bot-msgs", {method: "POST", body: {reset: true}});\n    toast("Reset done"); delete cache.botmsgs; loadView(true);\n  },\n'
