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
- 🎧 **Personal playlists:** `/playlist save/load/list/show/delete <naam>`,
  `/playlist add <naam> | <song>` (max 10 playlists, 50 gaane har ek mein)
- ❤️ **Favourites:** `/fav add/play/remove/clear` + now-playing par ❤️ button
- 🎚️ **Audio effects:** `/effect bass|nightcore|slowed|lofi|8d|off` aur
  `/speed 0.5–2.0` (admin; gaana shuru se naye effect ke saath chalta hai)
- 📻 **Radio/mood stations:** `/radio lofi|party|romantic|punjabi|workout|…`
  — mood ke 10 gaane shuffle karke queue mein
- ⬆️ **Fair DJ queue:** `/upvote <number>` — zyada vote wala gaana pehle,
  apne gaane ko vote nahi, ek user ek vote
- 🏆 `/top` — top listeners (sabse zyada gaane mangane wale) + top gaane
- 😴 `/sleep 30` — sleep timer, time khatam hote hi playback band (admin)
- 🔎 **Inline search:** kisi bhi chat mein `@botusername song` — result
  tap karne par group mein `/play` ho jata hai (BotFather `/setinline` on karo)
- 📢 `/channelplay` — channel play ka note (linked discussion group wala tareeka)
- ✨ **Clean inline UI:** `/help` grouped categories (Play/Queue/Library/
  Effects/Radio/Admin), menus button se **usi message mein edit** hote hain,
  player card par Pause/Skip/Stop/Vote/Fav/Queue/Loop/Effect/Radio/Sleep/
  Lyrics buttons, queue mein ⬆️ upvote + 🔄 refresh buttons
- Now-playing card thumbnail photo ke saath aata hai
- `/queue` — now playing + poori queue
- 🟢 **Spotify sab kuch:** `/spotify <song>` search with buttons, aur
  `/play <Spotify track/album/playlist/artist link>` — poori playlist queue mein
- `/pause` `/resume` `/skip` `/stop` `/volume 0-200` — admin controls
- Gaana khatam hote hi queue ka agla gaana automatic
- Assistant group mein na ho to bot khud join karne ki koshish karta hai
  (public group) ya saaf message deta hai ki kise add karna hai
- Stream URL play hone se just pehle fresh resolve hota hai (expiry problem nahi)

## Commands (poori list)

| Command | Kaam | Kaun |
|---|---|---|
| `/start`, `/help` | Help message | sab |
| `/ping` | Bot online hai ya nahi | sab |
| `/play <song / YouTube / Spotify link>` | Voice chat mein bajao ya queue mein daalo | sab (group) |
| `/vplay <song>` | MP4 video voice chat mein | sab (group) |
| `/spotify <song / link>` (`/splay` bhi) | Spotify search buttons ke saath / link play | sab (group) |
| `/download <song>` (`/song`, `/mp3` bhi) | MP3 download karke chat mein bhejo | sab |
| `/search <song>` | YouTube results, button se choose karo | sab (group) |
| `/trending` | Trending gaane, button se choose karo | sab (group) |
| `/queue` | Ab baj raha hai + queue | sab (group) |
| `/lyrics [song]` | Bol (bina naam ke = ab baj raha gaana) | sab |
| `/voteskip` | Vote se skip (aadhe listeners ke vote) | sab (group) |
| `/history` | Haal mein baje gaane | sab (group) |
| `/stats` | Bot ke aankde | sab |
| `/pause`, `/resume`, `/skip`, `/stop` | Playback controls | admin / owner |
| `/volume 0-200` | Awaaz set karo | admin / owner |
| `/loop track\|queue\|off` | Loop mode | admin / owner |
| `/seek 1:30` | Gaane mein aage-peeche jao | admin / owner |
| `/shuffle`, `/remove 3`, `/clearqueue` | Queue badlo | admin / owner |
| `/autoplay on\|off` | Queue khatam ho to suggestion bajao | admin / owner |
| `/playlist save/load/list/show/delete <naam>` | Apni playlist banao/bajao | sab (load group mein) |
| `/playlist add <naam> \| <song>` | Playlist mein gaana jodo | sab |
| `/fav`, `/fav add [song]`, `/fav play [n]`, `/fav remove <n>`, `/fav clear` | Favourite gaane | sab (play group mein) |
| `/effect bass\|nightcore\|slowed\|lofi\|8d\|off` | Audio effect preset | admin / owner |
| `/speed 0.5–2.0` (`/speed off` = normal) | Playback speed | admin / owner |
| `/radio [station]` | Mood station ke 10 gaane queue mein | sab (group) |
| `/upvote <number>` | Queue ke gaane ko upar lao | sab (group) |
| `/top` (`/rankings`, `/leaderboard`) | Top listeners + top gaane | sab |
| `/sleep <minutes>`, `/sleep off` | Sleep timer | admin / owner |
| `/channelplay` | Channel mein play ka note | sab |

Now-playing card par Pause / Resume / Skip / Stop / Vote Skip / ❤️ Fav /
Queue / Loop / Effect / Radio / Sleep / Lyrics buttons hain (Vote, Fav,
Queue, Lyrics aur menus sabke liye; controls aur menu choices admin
only). `/help`, `/effect`, `/speed`, `/radio`, `/sleep`, `/queue` ke
menus button dabane par usi message mein edit ho jate hain — chat mein
spam nahi hota.

> **Playlists/favourites/rankings ki sachchai:** default mein ye memory
> mein rehte hain — bot restart/redeploy par reset ho jayenge (free tier
> ki disk bhi ephemeral hoti hai). `LIBRARY_FILE` env var mein JSON file
> ka path do to playlists/favourites us file mein save honge; rankings
> hamesha memory mein hi rehti hain.
>
> **Effects note:** effect/speed sirf audio par lagta hai. `/vplay` video
> ke saath nightcore/slowed/speed badalne se audio-video sync bigad
> sakta hai. Effect badalne par gaana shuru se chalta hai (bot elapsed
> time track nahi karta).
>
> **Channel play:** bot group voice chat ke liye hai. Channel mein
> members command nahi bhej sakte, isliye channel live mein seedha play
> supported/tested nahi hai — channel se linked discussion group mein
> voice chat chala kar wahan `/play` karo. `/channelplay` bhi yahi
> samjhata hai.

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
Inline search ke liye `/setinline` → apna bot → placeholder text (jaise
`Song ka naam likho…`) set karke inline mode **on** karo, tabhi
`@botusername song` chalega.
Chaaho to `/setcommands` → apna bot → ye list paste kar do, taaki Telegram
command menu mein saare commands dikhein:

```
play - Voice chat mein gaana bajao
vplay - Video voice chat mein chalao
spotify - Spotify par search karo
download - MP3 download karo
search - YouTube par search karo
trending - Trending gaane
queue - Ab baj raha hai aur queue
lyrics - Gaane ke bol
voteskip - Vote se skip
history - Haal mein baje gaane
stats - Bot ke aankde
pause - Pause karo (admin)
resume - Resume karo (admin)
skip - Skip karo (admin)
stop - Band karo (admin)
volume - Awaaz 0-200 (admin)
loop - Loop track/queue/off (admin)
seek - Seek 1:30 (admin)
shuffle - Queue shuffle (admin)
remove - Queue se hatao (admin)
clearqueue - Queue saaf karo (admin)
autoplay - Autoplay on/off (admin)
playlist - Apni playlist save/load karo
fav - Favourite gaane
effect - Bass/nightcore/lofi/8d effect (admin)
speed - Speed 0.5-2.0 (admin)
radio - Mood station bajao
upvote - Queue ke gaane ko upvote karo
top - Top listeners aur top gaane
sleep - Sleep timer (admin)
channelplay - Channel play note
ping - Bot check
help - Help
```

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
| `PORT` | ❌ | Health server port, default `10000` (Render khud set karta hai) |
| `MAX_DURATION_SECONDS` | ❌ | Default `1200` (20 min) |
| `YTDLP_COOKIES_FILE` | ❌ | YouTube block ho to cookies.txt ka path |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | ❌ | Spotify search/playlist ke liye |
| `LIBRARY_FILE` | ❌ | Playlists/favourites save karne ki JSON file ka path (bina iske memory mein, restart par reset) |

## YouTube block ho jaye to
Logs/messages mein "YouTube ne server ko block kiya" aaye to: dummy Google
account se cookies.txt export karo → Render → Environment → Secret Files mein
`cookies.txt` add karo → `YTDLP_COOKIES_FILE=/etc/secrets/cookies.txt` set
karke redeploy karo.

## Local test
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # ffmpeg system par chahiye
cp .env.example .env              # values bharo
set -a && source .env && set +a   # env vars load karo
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
  lyrics.py    LRCLIB se lyrics (free, no API key)
  library.py   personal playlists, favourites, rankings
  effects.py   bass/nightcore/slowed/lofi/8d presets + speed (ffmpeg filters)
  radio.py     radio/mood stations
  ui.py        grouped help, inline menus, player card buttons
  config.py    environment variables (validation ke saath)
tests/         unit tests (python -m unittest discover -s tests)
generate_session.py   assistant session banane ke liye
Dockerfile / render.yaml   one-click free deploy
.env.example   saare env vars, comments ke saath
```

## Troubleshooting

| Problem | Wajah / fix |
|---|---|
| Bot jawab hi nahi de raha | Free service so gayi hai — browser mein `https://<service>.onrender.com/health` kholo, ~1 minute ruko |
| "Voice chat chalu nahi hai" | Group mein pehle voice chat start karo, phir `/play` |
| "Assistant group mein nahi hai" | Assistant account ko group mein add karo (public group mein bot khud join karne ki koshish karta hai) |
| Gaana baj raha hai par awaaz nahi | Assistant voice chat mein mute to nahi? `/volume 100` try karo, phir `/skip` karke dobara `/play` |
| "YouTube ne server ko block kiya" | Neeche wala cookies step follow karo, ya kuch der baad try karo |
| Spotify search/playlist nahi chal raha | `SPOTIFY_CLIENT_ID` + `SPOTIFY_CLIENT_SECRET` dono set karo (upar Spotify setup) |
| Controls "sirf admins" bol rahe hain | Ya group admin bano, ya apni numeric ID `OWNER_ID` mein daalo |
| Deploy par config error | Logs mein env var ka naam likha aayega — `.env.example` se match karke value check karo |

Sirf wahi content play/share karo jiske rights tumhare paas hain ya jo
personal use ke liye allowed hai. Copyright rules aur Telegram/YouTube
Terms ka dhyan rakho.
