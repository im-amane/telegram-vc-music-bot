"""Assistant account ki SESSION_STRING generate karo — sirf apne computer par.

Usage:
    pip install pyrofork TgCrypto
    python generate_session.py

API_ID / API_HASH https://my.telegram.org se milte hain.
Jo session string mile, wo us account ka poora login hai:
kisi ko mat bhejo, GitHub par mat daalo, sirf Render ke
environment variable mein daalo.
"""

import asyncio

from pyrogram import Client


async def main() -> None:
    api_id_raw = input("API_ID: ").strip()
    if not api_id_raw.isdigit():
        raise SystemExit("API_ID numeric hona chahiye (my.telegram.org wala number).")
    api_id = int(api_id_raw)
    api_hash = input("API_HASH: ").strip()
    if not api_hash:
        raise SystemExit("API_HASH khaali hai (my.telegram.org se copy karo).")
    print("\nAssistant wale (dusre) Telegram account se login hoga.")
    print("Phone number, OTP aur 2FA password manga jayega.\n")
    async with Client(
        "assistant-session", api_id=api_id, api_hash=api_hash, in_memory=True
    ) as app:
        session = await app.export_session_string()
        me = await app.get_me()
        print(f"\n✅ Login ho gaya: {me.first_name} (@{me.username})")
        print("\nSESSION_STRING (secret hai, sambhal ke rakho):\n")
        print(session)


if __name__ == "__main__":
    asyncio.run(main())
