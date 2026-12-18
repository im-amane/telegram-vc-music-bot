# 🎵 Telegram Voice-Chat Music Bot — Free Deploy (No Credit Card)

Group voice chat mein gaana bajane wala professional music bot.
**Render free tier** ke liye banaya gaya hai — credit card nahi chahiye.

## Features

- `/play <song>` — voice chat mein bajao, baj raha ho to queue mein lag jata hai
- `/vplay <song>` — **MP4 video** voice chat mein (480p, free tier ke hisaab se)
- `/download <song>` — **MP3 download** karke chat mein bhejta hai (`/song`, `/mp3` bhi)
- `/autoplay on/off` — queue khatam ho to **similar gaana suggestion** khud bajega
- Now-playing message par **Pause / Resume / Skip / Stop buttons** (admin only)
- `/loop track|queue|off` • `/seek 1:30` • `/shuffle` • `/remove 3` • `/clearqueue`
- `/lyrics` — gaane ke bol (LRCLIB, free) • `/search` — YouTube results buttons ke saath
- `/trending` — trending gaane • `/voteskip` — vote se skip (button bhi hai)
- `/history` — haal mein baje gaane • `/stats` — bot ke aankde
- Now-playing card thumbnail photo ke saath aata hai
- `/queue` — now playing + poori queue
- 🟢 **Spotify sab kuch:** `/spotify <song>` search with buttons, aur
  `/play <Spotify track/album/playlist/artist link>` — poori playlist queue mein
- `/pause` `/resume` `/skip` `/stop` `/volume 0-200` — admin controls
- Gaana khatam hote hi queue ka agla gaana automatic
- Assistant group mein na ho to bot khud join karne ki koshish karta hai
  (public group) ya saaf message deta hai ki kise add karna hai
- Stream URL play hone se just pehle fresh resolve hota hai (expiry problem nahi)

## ⚠️ Do cheezein pehle samajh lo

### 1. Ek "assistant" account chahiye
Telegram bots khud voice chat join nahi kar sakte. Isliye ek **dusra Telegram
account** (alag number) assistant banta hai — wahi voice chat mein gaana bajata
hai, bot sirf commands leta hai. Ye har VC music bot ka tareeka hai.

- Apna **main account assistant mat banao** — alag number wala account rakho
- `SESSION_STRING` us account ka **poora login** hai. Kisi ko mat bhejo,
  GitHub par kabhi mat daalo. Sirf Render ke environment variable mein jayegi.

### 2. Free tier ki sachchai
Render free service **15 minute bina HTTP traffic ke so jati hai**. Is bot mein
health server hai, lekin Telegram messages HTTP traffic nahi hote — matlab:

- Bot soya ho to pehla `/play` miss ho sakta hai. Browser mein apni Render URL
  (`https://<service>.onrender.com/health`) khol kar bot ko jagao, ~1 minute
  mein online ho jayega, phir `/play` karo.
- Lambi listening session (15+ minute bina kisi ke URL khole) mein service so
  sakti hai aur gaana ruk sakta hai.

Ye kisi bhi no-credit-card free host ki limit hai — 24×7 VC bot ke liye paid
VPS chahiye hota hai. Personal/small group use ke liye ye setup bilkul theek hai.
Bandwidth bhi limited hai (~5 GB/month free workspace), isliye bot ko public
viral mat karo.

## Deploy — step by step

### 1. API ID / Hash lo
[my.telegram.org](https://my.telegram.org) → API development tools →
app banao → `API_ID` aur `API_HASH` copy karo.

### 2. Bot banao
[@BotFather](https://t.me/BotFather) → `/newbot` → token copy karo.
Phir `/setprivacy` → apna bot → **Disable** (group commands ke liye).

### 3. Assistant session banao (apne computer par)
```bash
pip install pyrofork TgCrypto
python generate_session.py
```
Assistant wale account ka number + OTP dalo, `SESSION_STRING` milegi.

### 4. Code GitHub par daalo
```bash
git init && git add . && git commit -m "VC music bot"
git branch -M main
git remote add origin https://github.com/<username>/telegram-vc-music-bot.git
git push -u origin main
```

### 5. Render par deploy karo (free, no card)
1. [render.com](https://render.com) par GitHub se sign up
2. **New → Blueprint** → repo select karo (`render.yaml` sab set kar dega)
3. Environment variables bharo: `API_ID`, `API_HASH`, `BOT_TOKEN`,
   `SESSION_STRING`, aur apni numeric ID `OWNER_ID` mein (optional)
4. Deploy dabao. Logs mein `bot @... | assistant @...` dikhe to ready hai 🎉

### 6. Group mein use karo
1. Bot **aur** assistant account, dono ko group mein add karo
2. Group mein **voice chat start** karo
3. `/play Kesariya Arijit Singh` 🎶

## 🟢 Spotify setup (free, 2 minute)

Spotify track **link** bina setup ke chalta hai. Search, playlist, album aur
artist top-tracks ke liye free Spotify app chahiye:

1. [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard)
   par login karke **Create app** karo (koi card nahi, Premium bhi nahi chahiye)
2. App settings se **Client ID** aur **Client Secret** copy karo
3. Render par `SPOTIFY_CLIENT_ID` aur `SPOTIFY_CLIENT_SECRET` env vars daal do

> Note: Spotify ka audio DRM-protected hota hai, koi bot use seedha stream
> nahi kar sakta. Ye bot Spotify se gaane ki jaankari (naam/artist/playlist)
> leta hai aur audio YouTube se resolve karke bajata hai — har VC music bot
> yahi karta hai. Playlist se zyada se zyada 50 gaane queue hote hain.

## Environment variables

| Variable | Required | Kaam |
|---|---|---|
| `API_ID` / `API_HASH` | ✅ | my.telegram.org se |
| `BOT_TOKEN` | ✅ | BotFather token |
| `SESSION_STRING` | ✅ | Assistant account session (secret!) |
| `OWNER_ID` | ❌ | Tumhari numeric ID — bina admin hue controls |
| `MAX_DURATION_SECONDS` | ❌ | Default `1200` (20 min) |
| `YTDLP_COOKIES_FILE` | ❌ | YouTube block ho to cookies.txt ka path |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | ❌ | Spotify search/playlist ke liye |

## YouTube block ho jaye to
Logs/messages mein "YouTube ne server ko block kiya" aaye to: dummy Google
account se cookies.txt export karo → Render → Environment → Secret Files mein
`cookies.txt` add karo → `YTDLP_COOKIES_FILE=/etc/secrets/cookies.txt` set
karke redeploy karo.

## Local test
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # ffmpeg system par chahiye
cp .env.example .env              # values bharo, phir export karke chalao
python -m app.main
```
Tests: `python -m unittest discover -s tests`

## Structure
```
app/
  main.py      bot + assistant + handlers + health server
  player.py    per-chat queue aur voice-chat playback
  youtube.py   yt-dlp se song resolve + stream URL
  spotify.py   Spotify search, track/album/playlist/artist
  config.py    environment variables
generate_session.py   assistant session banane ke liye
Dockerfile / render.yaml   one-click free deploy
```

Sirf wahi content play/share karo jiske rights tumhare paas hain ya jo
personal use ke liye allowed hai. Copyright rules aur Telegram/YouTube
Terms ka dhyan rakho.
