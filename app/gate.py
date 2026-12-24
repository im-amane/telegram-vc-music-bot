"""Ani World cross-join gate: Music entry Anime News, phir 1-1 karke saare 6."""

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
