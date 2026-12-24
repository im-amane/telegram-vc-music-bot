"""Ani World soft cross-links: bina force, rotating symbol link buttons."""

CHAIN=[("📰","Anime News","AniWorld_AnimeNews"),
       ("💬","We Are Sword","weare_sword"),
       ("📢","AniWorld Updates","AniWorldUpdates"),
       ("📣","Announcements","AniWorldAnnouncements"),
       ("🆘","Support","you_know_support"),
       ("🎧","Ask and Listen","ask_and_listen")]
_JOINED={"member","administrator","creator","owner"}

async def gate_next(client,user_id,owner_id=None):
    """Agla missing chat, sab joined to None. Check fail = skip (fail-open)."""
    if owner_id and user_id==owner_id: return None
    for sym,name,uname in CHAIN:
        try:
            m=await client.get_chat_member("@"+uname,user_id)
            if str(getattr(m.status,"value",m.status)).lower() not in _JOINED: return (sym,name,uname)
        except Exception:
            continue  # bot wahan admin nahi / check fail: user block nahi
    return None

def gate_card(missing):
    from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    sym,name,uname=missing
    text=(f"<b>{sym} {name} Join Karo</b>\n"
          "Music sunne ke liye ye join karna hai.\n\n"
          f"<blockquote>{sym} <b>{name}</b>\n"
          "✅ Join karke <b>Joined — Check</b> dabao</blockquote>")
    kb=InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{sym} Join {name}",url=f"https://t.me/{uname}")],
        [InlineKeyboardButton("✅ Joined — Check",callback_data="gatecheck")],
        [InlineKeyboardButton("👑 Owner",url="https://t.me/im_amane"),
         InlineKeyboardButton("✖ Cancel",callback_data="gatecancel")]])
    return text,kb

def cross_links(seed=None):
    """Rotating 2 soft link buttons (label,url), bina force."""
    import time as _t
    i=(int(_t.time())//3600 if seed is None else int(seed))%len(CHAIN)
    return [(f"{CHAIN[(i+j)%len(CHAIN)][0]} {CHAIN[(i+j)%len(CHAIN)][1]}",
             f"https://t.me/{CHAIN[(i+j)%len(CHAIN)][2]}") for j in range(2)]

async def special_missing(client,user_id,sym,name,uname,owner_id=None):
    """Ek valuable feature ke liye ek chat gate. Check fail = None (fail-open)."""
    if owner_id and user_id==owner_id: return None
    try:
        m=await client.get_chat_member("@"+uname,user_id)
        if str(getattr(m.status,"value",m.status)).lower() not in _JOINED:
            return (sym,name,uname)
    except Exception:
        return None
    return None
