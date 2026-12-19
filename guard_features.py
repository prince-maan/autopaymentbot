# -*- coding: utf-8 -*-
"""
Guard features (bot.py के अंदर से install(globals()) से जुड़ता है):

1. Phone ping (MacroDroid): फ़ोन हर X मिनट में /sms-webhook/<secret>/ping पर request भेजता है.
   Ping बंद हो जाए तो Admin DM और/या Log channel पर alert जाता है. वापस आए तो "connected" message.
   Interval Dashboard > Phone connection से सेट होता है (2 मिनट से 2 घंटे या कोई भी संख्या).

2. Force join: non-admin users को बोट इस्तेमाल करने से पहले चैनल join करना होता है.
   Text, buttons और Retry label Dashboard > Force join से बदलते हैं. Default में बंद रहता है.
"""
import time
import threading
from types import SimpleNamespace
from flask import request, jsonify
from telebot.types import InlineKeyboardMarkup

G = {}  # bot.py के globals (install पर भरता है)

PHONE_DEFAULT = {"enabled": True, "interval_min": 20, "alert_to": "both"}  # alert_to: admin | channel | both
FJ_DEFAULT = {
    "enabled": False,
    "text": "🔒 <b>Please join our channel first.</b>\n\nAfter joining, tap 🔄 Retry below.",
    "retry_label": "🔄 Retry",
    "channels": [],  # [{"button": "...", "url": "https://...", "chat": "-100... or @name (optional)"}]
}
FJ_PENDING = {}  # user_id -> {"text", "mid"}: जिस /start पर gate लगा, Retry के बाद वहीं दोबारा खुले

# ---------------- helpers ----------------
def _doc(key, default):
    try:
        doc = G["settings_col"].find_one({"_id": key}) or {}
    except Exception:
        doc = {}
    out = dict(default)
    out.update({k: v for k, v in doc.items() if k != "_id"})
    return out

def _save_doc(key, data):
    G["settings_col"].update_one({"_id": key}, {"$set": data}, upsert=True)

def _chat_value(chat):
    s = str(chat).strip()
    if s.lstrip("-").isdigit(): return int(s)
    return s if s.startswith("@") else "@" + s

# ---------------- 1. phone ping + watchdog ----------------
def phone_ping(secret):
    if secret != G["SMS_HOOK_SECRET"]: return "forbidden", 403
    now = time.time()
    prev = G["settings_col"].find_one_and_update(
        {"_id": "phone_ping"},
        {"$set": {"last_seen": now, "last_seen_str": G["get_ist_time"](), "alerted": False}},
        upsert=True, return_document=False)
    if prev and prev.get("alerted"):
        _alert("✅ <b>Phone connected again.</b>\nMacroDroid ping received at " + G["get_ist_time"]() + ".")
    return "pong", 200

def _alert(text):
    target = _doc("phone_cfg", PHONE_DEFAULT).get("alert_to", "both")
    if target in ("admin", "both"):
        try: G["orig_send_message"](G["ADMIN_ID"], text, parse_mode="HTML")
        except Exception as e: print(f"ℹ️ phone alert (admin) failed: {e}", flush=True)
    if target in ("channel", "both"):
        try: G["orig_send_message"](G["DB_CHANNEL_ID"], text, parse_mode="HTML")
        except Exception as e: print(f"ℹ️ phone alert (channel) failed: {e}", flush=True)

def _watch_once():
    cfg = _doc("phone_cfg", PHONE_DEFAULT)
    if not cfg.get("enabled"): return
    doc = G["settings_col"].find_one({"_id": "phone_ping"}) or {}
    last = doc.get("last_seen")
    if not last or doc.get("alerted"): return  # कभी connect नहीं हुआ, या alert पहले ही जा चुका
    limit = int(cfg.get("interval_min", 20)) * 2 * 60 + 120  # interval के दोगुने + 2 मिनट की छूट
    silent_min = int((time.time() - last) // 60)
    if time.time() - last > limit:
        G["settings_col"].update_one({"_id": "phone_ping"}, {"$set": {"alerted": True}})
        _alert(f"⚠️ <b>Phone disconnected</b>\n"
               f"No ping from MacroDroid for <b>{silent_min} min</b> (last seen: {doc.get('last_seen_str', '')}).\n\n"
               f"Possible reasons:\n• Phone is off or has no internet\n"
               f"• MacroDroid was stopped, or battery saver closed it\n• SMS permission was removed\n\n"
               f"Please open MacroDroid on the phone and check the connection.")

def _watch_loop():
    while True:
        time.sleep(30)
        try: _watch_once()
        except Exception as e: print(f"ℹ️ phone watchdog: {e}", flush=True)

def api_phone_get():
    cfg = _doc("phone_cfg", PHONE_DEFAULT)
    doc = G["settings_col"].find_one({"_id": "phone_ping"}) or {}
    return jsonify({
        "cfg": cfg,
        "ever": bool(doc.get("last_seen")),
        "last_ts": doc.get("last_seen") or 0,
        "last_seen": doc.get("last_seen_str", ""),
        "ping_url": request.host_url.rstrip("/") + "/sms-webhook/" + G["SMS_HOOK_SECRET"] + "/ping",
    })

def api_phone_set():
    d = request.get_json(silent=True) or {}
    try: interval = int(d.get("interval_min"))
    except (TypeError, ValueError): return jsonify({"error": "Minutes संख्या में डालें (जैसे 20)"}), 400
    if not 1 <= interval <= 1440: return jsonify({"error": "Minutes 1 से 1440 के बीच होने चाहिए"}), 400
    to = d.get("alert_to", "both")
    if to not in ("admin", "channel", "both"): return jsonify({"error": "Alert target गलत है"}), 400
    _save_doc("phone_cfg", {"enabled": bool(d.get("enabled")), "interval_min": interval, "alert_to": to})
    return jsonify({"ok": True})

# ---------------- 2. force join ----------------
def _fj_cfg():
    doc = G["get_cached_setting"]("force_join") or {}  # cache से पढ़ता है (हर message पर DB न छुए)
    out = dict(FJ_DEFAULT)
    out.update({k: v for k, v in doc.items() if k != "_id"})
    return out

def _fj_missing(user_id):
    cfg = _fj_cfg()
    if not cfg.get("enabled"): return []
    missing = []
    for ch in cfg.get("channels") or []:
        chat = (ch.get("chat") or "").strip()
        if not chat: continue  # check नहीं करना तो skip
        try:
            status = G["bot"].get_chat_member(_chat_value(chat), user_id).status
        except Exception as e:
            print(f"ℹ️ force-join check skipped ({chat}): {e}", flush=True)
            continue
        if status in ("left", "kicked"): missing.append(ch)
    return missing

def fj_gate(user_id, text=None, message_id=None):
    """True लौटे तो मतलब user को gate दिखाया गया और आगे का काम रोकना है"""
    if G["is_admin"](user_id): return False
    if not _fj_missing(user_id): return False
    if text is not None: FJ_PENDING[user_id] = {"text": text, "mid": message_id}
    cfg = _fj_cfg()
    m = InlineKeyboardMarkup()
    for ch in cfg.get("channels") or []:
        if ch.get("button") and ch.get("url"):
            m.row(G["kbtn"](ch["button"][:64], url=ch["url"]))
    m.row(G["kbtn"]((cfg.get("retry_label") or "🔄 Retry")[:64], callback_data="fj_retry"))
    G["bot"].send_message(user_id, cfg.get("text") or FJ_DEFAULT["text"], reply_markup=m, parse_mode="HTML", msg_type="general")
    return True

def fj_retry(call):
    bot = G["bot"]
    uid = call.message.chat.id
    if _fj_missing(uid):
        try: bot.answer_callback_query(call.id, "Please join the channel first, then tap Retry.", show_alert=True)
        except Exception: pass
        return
    try: bot.delete_message(uid, call.message.message_id)
    except Exception: pass
    try: bot.answer_callback_query(call.id, "✅ Access unlocked")
    except Exception: pass
    pend = FJ_PENDING.pop(uid, None)
    if pend and (pend.get("text") or "").startswith("/start"):
        ns = SimpleNamespace(chat=SimpleNamespace(id=uid), from_user=call.from_user, text=pend["text"],
                             message_id=pend.get("mid") or call.message.message_id, content_type="text", json={})
        G["start_command"](ns)  # वही course/link दोबारा खुलेगा
    else:
        bot.send_message(uid, "✅ Access unlocked. Please tap your option again.", msg_type="general")

def api_fj_get():
    return jsonify(_fj_cfg())

def api_fj_set():
    d = request.get_json(silent=True) or {}
    chans = []
    for ch in (d.get("channels") or [])[:10]:
        button, url = (ch.get("button") or "").strip(), (ch.get("url") or "").strip()
        if not button and not url: continue
        if not button: return jsonify({"error": "हर channel के लिए button का नाम भरें"}), 400
        if not url.startswith("https://"): return jsonify({"error": f"'{button}': link https:// से शुरू होना चाहिए"}), 400
        chans.append({"button": button[:64], "url": url, "chat": (ch.get("chat") or "").strip()})
    text = (d.get("text") or "").strip()
    if not text: return jsonify({"error": "Message text खाली नहीं हो सकता"}), 400
    _save_doc("force_join", {
        "enabled": bool(d.get("enabled")),
        "text": text[:1000],
        "retry_label": (d.get("retry_label") or "🔄 Retry").strip()[:40],
        "channels": chans,
    })
    G["invalidate_cache"]("force_join")
    return jsonify({"ok": True})

# ---------------- install ----------------
def install(g):
    global G
    G = g
    if not g.get("DB_READY"): return  # setup mode में कुछ नहीं (setup के बाद restart होता है)
    app = g["app"]
    require_auth = g["require_auth"]
    app.add_url_rule("/sms-webhook/<secret>/ping", "phone_ping", phone_ping, methods=["GET", "POST"])
    app.add_url_rule("/dashboard/api/phone", "api_phone_get", require_auth(api_phone_get), methods=["GET"])
    app.add_url_rule("/dashboard/api/phone", "api_phone_set", require_auth(api_phone_set), methods=["POST"])
    app.add_url_rule("/dashboard/api/force-join", "api_fj_get", require_auth(api_fj_get), methods=["GET"])
    app.add_url_rule("/dashboard/api/force-join", "api_fj_set", require_auth(api_fj_set), methods=["POST"])
    g["fj_gate"] = fj_gate
    g["fj_retry"] = fj_retry
    threading.Thread(target=_watch_loop, daemon=True).start()
