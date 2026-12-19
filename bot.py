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
CHANNEL_TAG = "@movies_4uz"

app = Client("auto_poster_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

PENDING_POSTS = {}
DRAFT_BATCH = {}

QUALITY_ORDER = {"480p": 1, "720p": 2, "1080p": 3, "2160p": 4, "4K": 5}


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


def detect_series_tag(text: str):
    norm = re.sub(r'[_\.\-\[\]\(\)]+', ' ', text)
    se_match = re.search(r'\bS(\d{1,2})\s*E(\d{1,3})\b', norm, flags=re.IGNORECASE)
    if not se_match:
        se_match = re.search(r'\bSeason\s*(\d{1,2})\s*Episode\s*(\d{1,3})\b', norm, flags=re.IGNORECASE)
    if se_match:
        s_num = int(se_match.group(1))
        e_num = int(se_match.group(2))
        return f"S{s_num:02d}E{e_num:02d}", (s_num, e_num)

    s_only = re.search(r'\b(?:S|Season)\s*(\d{1,2})\b', norm, flags=re.IGNORECASE)
    if s_only:
        s_num = int(s_only.group(1))
        return f"Season {s_num}", (s_num, 0)

    return None, (0, 0)


def extract_movie_details(raw_text: str):
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    links_with_sort = []
    seen_labels = set()
    title_source = ""

    all_urls = re.findall(r'(https?://\S+)', raw_text)
    for idx, link in enumerate(all_urls):
        context_line = ""
        for i, line in enumerate(lines):
            if link in line:
                prev_text = ""
                for back in range(1, 3):
                    if i - back >= 0:
                        cand = lines[i - back]
                        if "http" in cand:
                            break
                        if not re.search(r'powerd?\s*by', cand, flags=re.IGNORECASE):
                            prev_text = cand
                            break
                context_line = f"{prev_text} {line}"
                if not title_source and prev_text:
                    title_source = prev_text
                break

        norm_context = re.sub(r'[_\.\-\[\]\(\)]+', ' ', context_line)
        q_match = re.search(r'\b(480p|720p|1080p|2160p|4k)\b', norm_context, flags=re.IGNORECASE)
        q_label = ("4K" if q_match.group(1).lower() == "4k" else q_match.group(1).lower()) if q_match else None
        q_rank = QUALITY_ORDER.get(q_label, 99) if q_label else 99

        series_tag, se_sort = detect_series_tag(context_line)

        if series_tag:
            if len(all_urls) > 1 and q_label and any(s[0] == series_tag for s in seen_labels):
                label = f"{series_tag} • {q_label}"
            else:
                label = series_tag
        elif len(all_urls) == 1:
            label = ""
        elif q_label:
            label = q_label
        else:
            label = f"Link {idx + 1}"

        if (label, link) not in seen_labels:
            seen_labels.add((label, link))
            links_with_sort.append((se_sort[0], se_sort[1], q_rank, label, link))

    links_with_sort.sort(key=lambda item: (item[0], item[1], item[2]))
    links_with_labels = [(item[3], item[4]) for item in links_with_sort]

    if not title_source:
        title_source = raw_text

    norm_full = re.sub(r'[_\.\-\[\]\(\)]+', ' ', raw_text)

    all_se = re.findall(r'\bS(\d{1,2})\s*E(\d{1,3})\b', norm_full, flags=re.IGNORECASE)
    if not all_se:
        all_se = re.findall(r'\bSeason\s*(\d{1,2})\s*Episode\s*(\d{1,3})\b', norm_full, flags=re.IGNORECASE)

    series_caption_line = None
    if all_se:
        seasons = sorted(set(int(s) for s, _ in all_se))
        episodes = sorted(set(int(e) for _, e in all_se))
        s_text = f"Season {seasons[0]}" if len(seasons) == 1 else f"Season {seasons[0]}-{seasons[-1]}"
        if len(episodes) == 1:
            series_caption_line = f"{s_text} • Episode {episodes[0]}"
        else:
            series_caption_line = f"{s_text} • Episodes {episodes[0]}-{episodes[-1]}"
    else:
        all_s = re.findall(r'\b(?:S|Season)\s*(\d{1,2})\b', norm_full, flags=re.IGNORECASE)
        if all_s:
            seasons = sorted(set(int(s) for s in all_s))
            if len(seasons) == 1:
                series_caption_line = f"Season {seasons[0]} (Complete)"
            else:
                series_caption_line = f"Season {seasons[0]}-{seasons[-1]}"

    clean_text = re.sub(r'https?://\S+', '', title_source)
    clean_text = re.sub(r'\.(mkv|mp4|avi|webm)', '', clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r'^.*?\bfile\s*name\s*[:\-]?\s*', '', clean_text.strip(), flags=re.IGNORECASE)
    clean_text = re.sub(r'^(?:hub\s*\||powerd?\s*by\s*[^\w]*\[?[^\]]*\]?)', '', clean_text.strip(), flags=re.IGNORECASE)
    clean_text = re.sub(r'[\:\|\.\_\-\(\)\[\]]+', ' ', clean_text).strip()

    year_match = re.search(r'\b(19\d{2}|20\d{2})\b', clean_text)
    year = year_match.group(1) if year_match else None

    if year:
        title = clean_text.split(year)[0].strip()
    else:
        title = re.split(
            r'\b(s\d{1,2}|season|480p|720p|1080p|2160p|4k|hindi|english|tamil|telugu|dual|multi|dubbed|web|webrip|hdrip|cam|esubs)\b',
            clean_text,
            flags=re.IGNORECASE
        )[0].strip()

    audio_tags = []
    if re.search(r'\bdual\s*audio\b', norm_full, re.IGNORECASE):
        audio_tags.append("Dual Audio")
    if re.search(r'\bmulti\s*audio\b', norm_full, re.IGNORECASE):
        audio_tags.append("Multi Audio")
    for lang in ["Hindi", "English", "Tamil", "Telugu", "Malayalam", "Kannada", "Bengali", "Korean", "Japanese"]:
        if re.search(rf'\b{lang}\b', norm_full, re.IGNORECASE):
            audio_tags.append(lang)
    audio_str = " + ".join(dict.fromkeys(audio_tags)) if audio_tags else "Original"

    qualities = re.findall(r'\b(480p|720p|1080p|2160p|4k)\b', norm_full, flags=re.IGNORECASE)
    unique_qualities = list(dict.fromkeys(["4K" if q.lower() == "4k" else q.lower() for q in qualities]))
    unique_qualities.sort(key=lambda q: QUALITY_ORDER.get(q, 99))
    quality_str = " | ".join(unique_qualities) if unique_qualities else "HD"

    return {
        "title": title,
        "year": year,
        "series_info": series_caption_line,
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
    async with aiohttp.ClientSession() as session:
        chosen = None

        # 1. Pehle /search/movie try karein EXACT primary_release_year ke saath
        if year:
            movie_url = "https://api.themoviedb.org/3/search/movie"
            params = {
                "api_key": TMDB_API_KEY,
                "query": title,
                "primary_release_year": year,
                "include_adult": "false"
            }
            async with session.get(movie_url, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = data.get("results", [])
                    for item in results:
                        release = item.get("release_date") or ""
                        if release.startswith(year):
                            chosen = item
                            break

        # 2. Agar movie me na mile, tab /search/tv check karein (web series ke liye)
        if not chosen and year:
            tv_url = "https://api.themoviedb.org/3/search/tv"
            params = {
                "api_key": TMDB_API_KEY,
                "query": title,
                "first_air_date_year": year,
                "include_adult": "false"
            }
            async with session.get(tv_url, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = data.get("results", [])
                    for item in results:
                        release = item.get("first_air_date") or ""
                        if release.startswith(year):
                            chosen = item
                            break

        # 3. Agar year diya hi nahi tha, tab /search/multi use karein
        if not chosen and not year:
            search_url = "https://api.themoviedb.org/3/search/multi"
            params = {
                "api_key": TMDB_API_KEY,
                "query": title,
                "include_adult": "false"
            }
            async with session.get(search_url, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = data.get("results", [])
                    if results:
                        chosen = results[0]

        if not chosen:
            return None

        backdrop_path = chosen.get("backdrop_path")
        poster_path = chosen.get("poster_path")
        if backdrop_path:
            poster_url = f"https://image.tmdb.org/t/p/w780{backdrop_path}"
        elif poster_path:
            poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}"
        else:
            poster_url = None

        movie_title = chosen.get("title") or chosen.get("name") or title
        release_date = chosen.get("release_date") or chosen.get("first_air_date") or year or "N/A"
        rating = round(chosen.get("vote_average", 0), 1)
        overview = chosen.get("overview", "")
        if len(overview) > 320:
            overview = overview[:317] + "..."

        return {
            "title": movie_title,
            "year": release_date[:4] if len(release_date) >= 4 else release_date,
            "rating": rating,
            "overview": overview,
            "poster_url": poster_url
        }


def esc_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_channel_keyboard(links):
    rows = []
    for label, url in links:
        if label:
            btn_text = f"▸ ᴡᴀᴛᴄʜ | ᴅᴏᴡɴʟᴏᴀᴅ ▾ • {label}"
        else:
            btn_text = "▸ ᴡᴀᴛᴄʜ | ᴅᴏᴡɴʟᴏᴀᴅ ▾"
        rows.append([{"text": btn_text, "url": url, "style": "success"}])

    if HOW_TO_OPEN_URL and HOW_TO_OPEN_URL.startswith("http") and "your_channel" not in HOW_TO_OPEN_URL:
        rows.append([
            {"text": "📖 ʜᴏᴡ ᴛᴏ ᴏᴘᴇɴ / ᴅᴏᴡɴʟᴏᴀᴅ", "url": HOW_TO_OPEN_URL, "style": "primary"}
        ])

    return {"inline_keyboard": rows}


async def build_and_send_preview(client, message, combined_text: str, fallback_photo_id: str = None):
    status_msg = await message.reply_text("⏳ **Poster aur details fetch ho rahi hain...**")

    info = extract_movie_details(combined_text)
    if not info["links"]:
        return await status_msg.edit_text("❌ Forward kiye message me koi valid link nahi mila.")

    tmdb = await fetch_tmdb_data(info["title"], info["year"])
    poster_bytes = None
    series_line = f"▸ <b>ꜱᴇᴀꜱᴏɴ :</b> {esc_html(info['series_info'])}\n" if info["series_info"] else ""

    if tmdb:
        story_block = (
            f"\n<blockquote expandable><b>📝ꜱᴛᴏʀʏ :</b> {esc_html(tmdb['overview'])}</blockquote>\n"
            if tmdb.get("overview")
            else "\n"
        )
        caption = (
            f"🎬 <b>{esc_html(tmdb['title'])} ({esc_html(str(tmdb['year']))})</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"▸ <b>ʀᴀᴛɪɴɢ :</b> {tmdb['rating']}/10  |  <b>ᴀᴜᴅɪᴏ :</b> {esc_html(info['audio'])}\n"
            f"{series_line}"
            f"▸ <b>Qᴜᴀʟɪᴛʏ :</b> {esc_html(info['quality'])}\n"
            f"{story_block}"
            f"\n◈ <b>ᴊᴏɪɴ ▸ {esc_html(CHANNEL_TAG)}</b>"
        )
        poster_bytes = await download_image(tmdb["poster_url"])
    else:
        caption = (
            f"🎬 <b>{esc_html(info['title'].title())}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"▸ <b>Qᴜᴀʟɪᴛʏ :</b> {esc_html(info['quality'])}\n"
            f"{series_line}"
            f"▸ <b>ᴀᴜᴅɪᴏ :</b> {esc_html(info['audio'])}\n"
            f"\n◈ <b>ᴊᴏɪɴ ▸ {esc_html(CHANNEL_TAG)}</b>"
        )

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
