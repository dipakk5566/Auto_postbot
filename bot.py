import os
import re
import io
import json
import asyncio
import aiohttp
from aiohttp import web
from pyrogram import Client, filters

# Render Environment Variables
API_ID = int(os.environ.get("API_ID"))
API_HASH = os.environ.get("API_HASH")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
TMDB_API_KEY = os.environ.get("TMDB_API_KEY")
CHANNEL_ID = int(os.environ.get("CHANNEL_ID"))
ADMIN_ID = int(os.environ.get("ADMIN_ID"))

# 👇 Aapka real "How to Open" post/video link:
HOW_TO_OPEN_URL = "https://t.me/movies4u_backup/1673"

# 👇 Optional: Agar post ke neeche apna @username box dikhana ho toh yahan daalein, warna "" khali chhod dein:
CHANNEL_TAG = "@movies_4uz"

app = Client("auto_poster_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

PENDING_POSTS = {}
DRAFT_BATCH = {}

TMDB_GENRES = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy",
    80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family",
    14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music",
    9648: "Mystery", 10749: "Romance", 878: "Sci-Fi", 10770: "TV Movie",
    53: "Thriller", 10752: "War", 37: "Western", 10759: "Action & Adventure",
    10765: "Sci-Fi & Fantasy"
}


async def tg_bot_api(method: str, payload: dict = None, photo_bytes: io.BytesIO = None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    async with aiohttp.ClientSession() as session:
        if photo_bytes:
            form = aiohttp.FormData()
            for k, v in payload.items():
                if v is not None:
                    form.add_field(k, json.dumps(v) if isinstance(v, (dict, list)) else str(v))
            photo_bytes.seek(0)
            form.add_field("photo", photo_bytes, filename="poster.jpg", content_type="image/jpeg")
            async with session.post(url, data=form) as resp:
                return await resp.json()
        else:
            async with session.post(url, json=payload) as resp:
                return await resp.json()


def extract_movie_details(raw_text: str):
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    links_with_labels = []
    seen_labels = set()
    title_source = ""

    all_urls = re.findall(r'(https?://\S+)', raw_text)
    for idx, link in enumerate(all_urls):
        context_line = ""
        for i, line in enumerate(lines):
            if link in line:
                prev_line = lines[i - 1] if i > 0 and "http" not in lines[i - 1] else ""
                context_line = f"{prev_line} {line}"
                if not title_source:
                    title_source = prev_line if prev_line else line
                break

        q_match = re.search(r'\b(480p|720p|1080p|2160p|4k)\b', context_line, flags=re.IGNORECASE)
        label = q_match.group(1).upper() if q_match else (f"Link {idx + 1}" if len(all_urls) > 1 else "Download")

        if label not in seen_labels:
            seen_labels.add(label)
            links_with_labels.append((label, link))

    if not title_source:
        title_source = raw_text

    clean_text = re.sub(r'https?://\S+', '', title_source)
    clean_text = re.sub(r'\.(mkv|mp4|avi|webm)', '', clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r'[\.\_\-\(\)\[\]]+', ' ', clean_text)

    year_match = re.search(r'\b(19\d{2}|20\d{2})\b', clean_text)
    year = year_match.group(1) if year_match else None

    if year:
        title = clean_text.split(year)[0].strip()
    else:
        title = re.split(
            r'\b(480p|720p|1080p|2160p|4k|hindi|english|tamil|telugu|dual|multi|dubbed|web|hdrip|cam|esubs)\b',
            clean_text,
            flags=re.IGNORECASE
        )[0].strip()

    audio_tags = []
    if re.search(r'\bdual\s*audio\b', raw_text, re.IGNORECASE):
        audio_tags.append("Dual Audio")
    if re.search(r'\bmulti\s*audio\b', raw_text, re.IGNORECASE):
        audio_tags.append("Multi Audio")
    for lang in ["Hindi", "English", "Tamil", "Telugu", "Malayalam", "Kannada", "Bengali", "Korean", "Japanese"]:
        if re.search(rf'\b{lang}\b', raw_text, re.IGNORECASE):
            audio_tags.append(lang)
    audio_str = ", ".join(dict.fromkeys(audio_tags)) if audio_tags else "Original"

    qualities = re.findall(r'\b(480p|720p|1080p|2160p|4k)\b', raw_text, flags=re.IGNORECASE)
    unique_qualities = list(dict.fromkeys([q.upper() if q.lower() == "4k" else q.lower() for q in qualities]))
    quality_str = " | ".join(unique_qualities) if unique_qualities else "HD"

    return {
        "title": title,
        "year": year,
        "audio": audio_str,
        "quality": quality_str,
        "links": links_with_labels
    }


async def download_image(url: str):
    if not url:
        return None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=15) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    photo_bytes = io.BytesIO(data)
                    photo_bytes.name = "poster.jpg"
                    return photo_bytes
    except Exception:
        return None
    return None


async def fetch_tmdb_data(title: str, year: str = None):
    search_url = "https://api.themoviedb.org/3/search/multi"
    params = {
        "api_key": TMDB_API_KEY,
        "query": title,
        "include_adult": "false"
    }
    async with aiohttp.ClientSession() as session:
        async with session.get(search_url, params=params) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
            results = data.get("results", [])
            if not results:
                return None

            chosen = results[0]
            if year:
                for item in results:
                    release = item.get("release_date") or item.get("first_air_date") or ""
                    if release.startswith(year):
                        chosen = item
                        break

            poster_path = chosen.get("poster_path")
            poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else None
            movie_title = chosen.get("title") or chosen.get("name") or title
            release_date = chosen.get("release_date") or chosen.get("first_air_date") or year or "N/A"
            rating = round(chosen.get("vote_average", 0), 1)

            genre_ids = chosen.get("genre_ids", [])
            genres = [TMDB_GENRES[gid] for gid in genre_ids if gid in TMDB_GENRES]
            genre_str = ", ".join(genres[:3]) if genres else "Movie / Series"

            return {
                "title": movie_title,
                "year": release_date[:4] if len(release_date) >= 4 else release_date,
                "rating": rating,
                "genres": genre_str,
                "poster_url": poster_url
            }


def esc_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_channel_keyboard(links):
    # Row 1: Quality buttons (Blue: style="primary")
    quality_row = [
        {"text": f"✦ {label} ✦", "url": url, "style": "success"}
        for label, url in links
    ]
    rows = [quality_row]

    # Row 2: How to Open button (Green: style="success")
    if HOW_TO_OPEN_URL and HOW_TO_OPEN_URL.startswith("http") and "your_channel" not in HOW_TO_OPEN_URL:
        rows.append([
            {"text": "✦ How To Open / Download ✦", "url": HOW_TO_OPEN_URL, "style": "primary"}
        ])

    return {"inline_keyboard": rows}


async def build_and_send_preview(client, message, combined_text: str, fallback_photo_id: str = None):
    status_msg = await message.reply_text("⏳ **Poster aur details fetch ho rahi hain...**")

    info = extract_movie_details(combined_text)
    if not info["links"]:
        return await status_msg.edit_text("❌ Forward kiye message me koi valid link nahi mila.")

    tmdb = await fetch_tmdb_data(info["title"], info["year"])
    poster_bytes = None
    divider = "••••••••••••••••••••••••••••••"

    if tmdb:
        caption = (
            f"⦿ <b>{esc_html(tmdb['title'])} ({esc_html(str(tmdb['year']))})</b>\n"
            f"<code>{divider}</code>\n"
            f"🔊 <b>Audio :</b> {esc_html(info['audio'])}\n"
            f"✨ <b>Quality :</b> {esc_html(info['quality'])}\n"
            f"🎞 <b>Genres :</b> {esc_html(tmdb['genres'])}\n"
            f"🏆 <b>Rating :</b> {tmdb['rating']}\n"
            f"<code>{divider}</code>"
        )
        poster_bytes = await download_image(tmdb["poster_url"])
    else:
        caption = (
            f"⦿ <b>{esc_html(info['title'].title())}</b>\n"
            f"<code>{divider}</code>\n"
            f"🔊 <b>Audio :</b> {esc_html(info['audio'])}\n"
            f"✨ <b>Quality :</b> {esc_html(info['quality'])}\n"
            f"<code>{divider}</code>"
        )

    if CHANNEL_TAG:
        caption += f"\n<blockquote><b>JOIN ➩ {esc_html(CHANNEL_TAG)}</b></blockquote>"

    channel_kb = build_channel_keyboard(info["links"])
    preview_kb = {
        "inline_keyboard": channel_kb["inline_keyboard"] + [[
            {"text": "✅ Post to Channel", "callback_data": "confirm_post", "style": "success"},
            {"text": "❌ Cancel", "callback_data": "cancel_post", "style": "danger"}
        ]]
    }

    saved_file_id = fallback_photo_id
    if poster_bytes:
        res = await tg_bot_api("sendPhoto", {
            "chat_id": message.chat.id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb
        }, photo_bytes=poster_bytes)
        if res.get("ok"):
            saved_file_id = res["result"]["photo"][-1]["file_id"]
    elif fallback_photo_id:
        await tg_bot_api("sendPhoto", {
            "chat_id": message.chat.id,
            "photo": fallback_photo_id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb
        })
    else:
        await tg_bot_api("sendMessage", {
            "chat_id": message.chat.id,
            "text": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb,
            "disable_web_page_preview": True
        })

    PENDING_POSTS[ADMIN_ID] = {
        "photo_id": saved_file_id,
        "caption": caption,
        "kb": channel_kb,
        "title": tmdb["title"] if tmdb else info["title"]
    }
    await status_msg.delete()


@app.on_message(filters.command("start") & filters.private)
async def start_cmd(client, message):
    await message.reply_text(
        "👋 **Auto-Poster Pro Ready!**\n\n"
        "• **Single Quality:** FileUp bot se message direct forward karein.\n"
        "• **Multi-Quality (480p/720p/1080p):** Pehle `/batch` likhein, teeno messages forward karein, aur `/done` bhejein."
    )


@app.on_message(filters.command("batch") & filters.private & filters.user(ADMIN_ID))
async def batch_start(client, message):
    DRAFT_BATCH[ADMIN_ID] = {"texts": [], "photo": None}
    await message.reply_text("📥 **Batch Mode ON!**\nAb FileUp bot se aaye 480p, 720p, 1080p messages direct forward karein. Sab forward karne ke baad `/done` bhejein.")


@app.on_message(filters.command("done") & filters.private & filters.user(ADMIN_ID))
async def batch_done(client, message):
    batch = DRAFT_BATCH.pop(ADMIN_ID, None)
    if not batch or not batch["texts"]:
        return await message.reply_text("❌ Batch khali hai. Pehle `/batch` bhej kar messages forward karein.")
    combined = "\n".join(batch["texts"])
    await build_and_send_preview(client, message, combined, batch["photo"])


@app.on_message(filters.private & filters.user(ADMIN_ID) & ~filters.command(["start", "batch", "done"]))
async def handle_incoming(client, message):
    raw_text = message.text or message.caption or ""
    if not raw_text:
        return await message.reply_text("❌ Is message me koi text ya caption nahi hai.")

    if ADMIN_ID in DRAFT_BATCH:
        DRAFT_BATCH[ADMIN_ID]["texts"].append(raw_text)
        if message.photo and not DRAFT_BATCH[ADMIN_ID]["photo"]:
            DRAFT_BATCH[ADMIN_ID]["photo"] = message.photo.file_id
        count = len(DRAFT_BATCH[ADMIN_ID]["texts"])
        return await message.reply_text(f"➕ **File #{count} add ho gayi.** Aur forward karein ya preview ke liye `/done` bhejein.")

    fallback_photo = message.photo.file_id if message.photo else None
    await build_and_send_preview(client, message, raw_text, fallback_photo)


@app.on_callback_query(filters.user(ADMIN_ID))
async def handle_callbacks(client, callback_query):
    data = callback_query.data

    if data == "cancel_post":
        PENDING_POSTS.pop(ADMIN_ID, None)
        await callback_query.message.delete()
        return await callback_query.answer("❌ Post cancel kar diya gaya.", show_alert=False)

    if data == "confirm_post":
        post = PENDING_POSTS.pop(ADMIN_ID, None)
        if not post:
            return await callback_query.answer("⚠️ Preview expire ho gaya hai, dobara forward karein.", show_alert=True)

        if post["photo_id"]:
            res = await tg_bot_api("sendPhoto", {
                "chat_id": CHANNEL_ID,
                "photo": post["photo_id"],
                "caption": post["caption"],
                "parse_mode": "HTML",
                "reply_markup": post["kb"]
            })
        else:
            res = await tg_bot_api("sendMessage", {
                "chat_id": CHANNEL_ID,
                "text": post["caption"],
                "parse_mode": "HTML",
                "reply_markup": post["kb"],
                "disable_web_page_preview": True
            })

        if res.get("ok"):
            await tg_bot_api("editMessageReplyMarkup", {
                "chat_id": callback_query.message.chat.id,
                "message_id": callback_query.message.id,
                "reply_markup": post["kb"]
            })
            await callback_query.answer("✅ Channel me post ho gaya!", show_alert=False)
            await callback_query.message.reply_text(f"✅ **Channel me publish ho gaya:** `{post['title']}`")
        else:
            await callback_query.answer("❌ Error aaya!", show_alert=True)
            await callback_query.message.reply_text(f"❌ **Channel me post karne me error:** `{res.get('description')}`")


async def health_check(request):
    return web.Response(text="Auto-Poster Bot is Running!")


async def main():
    web_app = web.Application()
    web_app.router.add_get("/", health_check)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 7860)
    await site.start()

    await app.start()
    print("Bot started successfully!")
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
