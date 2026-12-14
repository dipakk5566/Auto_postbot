import os
import re
import io
import asyncio
import aiohttp
from aiohttp import web
from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# Environment Variables
API_ID = int(os.environ.get("API_ID"))
API_HASH = os.environ.get("API_HASH")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
TMDB_API_KEY = os.environ.get("TMDB_API_KEY")
CHANNEL_ID = int(os.environ.get("CHANNEL_ID"))  # Main Channel ID (-100...)
ADMIN_ID = int(os.environ.get("ADMIN_ID"))      # Aapki Telegram User ID

app = Client("auto_poster_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)


def extract_movie_info(text: str):
    url_match = re.search(r'(https?://\S+)', text)
    link = url_match.group(1) if url_match else None

    clean_text = re.sub(r'https?://\S+', '', text)
    clean_text = re.sub(r'\.(mkv|mp4|avi|webm)', '', clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r'[\.\_\-\(\)\[\]]+', ' ', clean_text)

    year_match = re.search(r'\b(19\d{2}|20\d{2})\b', clean_text)
    year = year_match.group(1) if year_match else None

    if year:
        title = clean_text.split(year)[0].strip()
    else:
        title = re.split(r'\b(480p|720p|1080p|2160p|4k|hindi|dubbed|web|hdrip|cam)\b', clean_text, flags=re.IGNORECASE)[0].strip()

    return title, year, link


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
            overview = chosen.get("overview", "")
            if len(overview) > 250:
                overview = overview[:247] + "..."

            return {
                "title": movie_title,
                "year": release_date[:4] if len(release_date) >= 4 else release_date,
                "rating": rating,
                "overview": overview,
                "poster_url": poster_url
            }


@app.on_message(filters.command("start") & filters.private)
async def start_cmd(client, message):
    await message.reply_text("👋 **Auto-Poster Bot Ready!**\nMujhe FileUp ka link aur movie naam forward karein, main poster ke saath channel me post kar dunga.")


@app.on_message(filters.private & filters.user(ADMIN_ID) & ~filters.command("start"))
async def handle_post(client, message):
    raw_text = message.text or message.caption or ""
    if not raw_text:
        return await message.reply_text("❌ Text ya caption me movie ka naam aur link hona zaroori hai.")

    status_msg = await message.reply_text("⏳ **Poster aur details fetch ho rahi hain...**")

    title, year, link = extract_movie_info(raw_text)
    if not link:
        return await status_msg.edit_text("❌ Message me koi valid link nahi mila.")

    tmdb = await fetch_tmdb_data(title, year)
    poster_file = None

    if tmdb:
        caption = (
            f"🎬 **{tmdb['title']} ({tmdb['year']})**\n"
            f"⭐ **Rating:** `{tmdb['rating']}/10`\n\n"
            f"📝 **Story:** _{tmdb['overview']}_\n\n"
            f"📥 **Watch / Download Now 👇**"
        )
        poster_file = await download_image(tmdb["poster_url"])
    else:
        caption = (
            f"🎬 **{title.title()}**\n\n"
            f"📥 **Watch / Download Now 👇**"
        )

    # Fallback: Agar TMDB poster download na ho aur original message me photo ho
    if not poster_file and message.photo:
        poster_file = message.photo.file_id

    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("▶️ Watch / Download Link", url=link)]
    ])

    try:
        if poster_file:
            await client.send_photo(
                chat_id=CHANNEL_ID,
                photo=poster_file,
                caption=caption,
                reply_markup=buttons
            )
        else:
            await client.send_message(
                chat_id=CHANNEL_ID,
                text=caption,
                reply_markup=buttons,
                disable_web_page_preview=True
            )
        await status_msg.edit_text(f"✅ **Channel me post ho gaya:** `{tmdb['title'] if tmdb else title}`")
    except Exception as e:
        await status_msg.edit_text(f"❌ **Channel me post karne me error:** `{e}`")


# Health Check Server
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
