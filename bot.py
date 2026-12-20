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
OMDB_API_KEY = os.environ.get("OMDB_API_KEY", "").strip()
CHANNEL_ID = int(os.environ.get("CHANNEL_ID"))
ADMIN_ID = int(os.environ.get("ADMIN_ID"))

# 👇 Aapka real "How to Open" post/video link:
HOW_TO_OPEN_URL = "https://t.me/movies4u_backup/1673"
CHANNEL_TAG = "@movies_4uz"

app = Client("auto_poster_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

PENDING_POSTS = {}
DRAFT_BATCH = {}

QUALITY_ORDER = {"480p": 1, "720p": 2, "1080p": 3, "2160p": 4, "4K": 5}

# Chhote superscript quality labels
QUALITY_SUP = {
    "480p": "⁴⁸⁰ᵖ",
    "720p": "⁷²⁰ᵖ",
    "1080p": "¹⁰⁸⁰ᵖ",
    "2160p": "²¹⁶⁰ᵖ",
    "4K": "⁴ᴷ",
}

LANG_MAP = {
    "hindi": "hi",
    "telugu": "te",
    "tamil": "ta",
    "malayalam": "ml",
    "kannada": "kn",
    "bengali": "bn",
    "korean": "ko",
    "japanese": "ja",
    "english": "en",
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


def detect_series_tag(text: str):
    norm = re.sub(r'[_\.\-\[\]\(\)]+', ' ', text)

    # 1. Episode range format: "EP 001-014", "Ep 1 to 14", "S01 Ep 1-4"
    range_match = re.search(
        r'\b(?:S(\d{1,2})\s*)?(?:EP|E|Episodes?)\s*(\d{1,4})\s*(?:-|to)\s*(\d{1,4})\b',
        text,
        flags=re.IGNORECASE
    )
    if range_match:
        s_num = int(range_match.group(1)) if range_match.group(1) else 0
        e_start = int(range_match.group(2))
        e_end = int(range_match.group(3))
        if s_num:
            return f"S{s_num:02d} • Ep {e_start}-{e_end}", (s_num, e_start)
        return f"Ep {e_start}-{e_end}", (0, e_start)

    # 2. Single S01E01 ya Season 1 Episode 1
    se_match = re.search(r'\bS(\d{1,2})\s*E(\d{1,3})\b', norm, flags=re.IGNORECASE)
    if not se_match:
        se_match = re.search(r'\bSeason\s*(\d{1,2})\s*Episode\s*(\d{1,3})\b', norm, flags=re.IGNORECASE)
    if se_match:
        s_num = int(se_match.group(1))
        e_num = int(se_match.group(2))
        return f"S{s_num:02d}E{e_num:02d}", (s_num, e_num)

    # 3. Single Episode bina season ke: "EP 15"
    e_only = re.search(r'\b(?:EP|Episode)\s*(\d{1,4})\b', norm, flags=re.IGNORECASE)
    if e_only:
        e_num = int(e_only.group(1))
        return f"Ep {e_num}", (0, e_num)

    # 4. Sirf Season: "S01" ya "Season 1"
    s_only = re.search(r'\b(?:S|Season)\s*(\d{1,2})\b', norm, flags=re.IGNORECASE)
    if s_only:
        s_num = int(s_only.group(1))
        return f"Season {s_num}", (s_num, 0)

    return None, (0, 0)


def extract_movie_details(raw_text: str):
    # Direct TMDB URL detect karein (movie ya tv)
    tmdb_url_match = re.search(r'themoviedb\.org/(movie|tv)/(\d+)', raw_text, flags=re.IGNORECASE)
    direct_tmdb = (tmdb_url_match.group(1).lower(), tmdb_url_match.group(2)) if tmdb_url_match else None

    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    raw_entries = []
    seen_links = set()
    title_source = ""

    all_urls = [u for u in re.findall(r'(https?://\S+)', raw_text) if "themoviedb.org" not in u.lower()]
    for idx, link in enumerate(all_urls):
        if link in seen_links:
            continue
        seen_links.add(link)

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
        raw_entries.append({
            "s": se_sort[0],
            "e": se_sort[1],
            "q_rank": q_rank,
            "q_label": q_label,
            "series_tag": series_tag,
            "link": link,
            "idx": idx,
        })

    # Sort by Season -> Episode -> Quality
    raw_entries.sort(key=lambda item: (item["s"], item["e"], item["q_rank"], item["idx"]))

    # Count occurrences of each series tag so ALL qualities of a season/range get superscript quality
    tag_counts = {}
    for entry in raw_entries:
        if entry["series_tag"]:
            tag_counts[entry["series_tag"]] = tag_counts.get(entry["series_tag"], 0) + 1

    links_with_labels = []
    total_links = len(raw_entries)
    for entry in raw_entries:
        st = entry["series_tag"]
        ql = entry["q_label"]
        q_sup = QUALITY_SUP.get(ql, ql) if ql else ""

        if st:
            # Web series button (no Watch | Download prefix)
            if tag_counts[st] > 1 and ql:
                btn_text = f"{st} {q_sup}"
            else:
                btn_text = st
        else:
            # Movie button
            if total_links == 1:
                btn_text = "▸ ᴡᴀᴛᴄʜ | ᴅᴏᴡɴʟᴏᴀᴅ ▾"
            elif ql:
                btn_text = f"▸ ᴡᴀᴛᴄʜ | ᴅᴏᴡɴʟᴏᴀᴅ ▾ {q_sup}"
            else:
                btn_text = f"▸ ᴡᴀᴛᴄʜ | ᴅᴏᴡɴʟᴏᴀᴅ ▾ {entry['idx'] + 1}"

        links_with_labels.append((btn_text, entry["link"]))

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

    # Sirf valid release years (1900-2027) ko year maano taaki 2099/2049 title me hi rahe
    all_years = re.findall(r'\b(19\d{2}|20\d{2})\b', clean_text)
    year = None
    for y in reversed(all_years):
        if int(y) <= 2027:
            year = y
            break

    if year:
        title = clean_text.split(year)[0].strip()
    else:
        title = re.split(
            r'\b(s\d{1,2}|season|ep|episode|480p|720p|1080p|2160p|4k|hindi|english|tamil|telugu|dual|multi|dubbed|web|webrip|hdrip|cam|esubs)\b',
            clean_text,
            flags=re.IGNORECASE
        )[0].strip()

    audio_tags = []
    if re.search(r'\bdual\s*audio\b', norm_full, re.IGNORECASE):
        audio_tags.append("Dual Audio")
    if re.search(r'\bmulti\s*audio\b', norm_full, re.IGNORECASE):
        audio_tags.append("Multi Audio")
    preferred_langs = []
    for lang, code in LANG_MAP.items():
        if re.search(rf'\b{lang}\b', norm_full, re.IGNORECASE):
            audio_tags.append(lang.capitalize())
            preferred_langs.append(code)
    if re.search(r'\bsouth\b', norm_full, re.IGNORECASE):
        for code in ("te", "ta", "ml", "kn", "hi"):
            if code not in preferred_langs:
                preferred_langs.append(code)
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
        "links": links_with_labels,
        "preferred_langs": preferred_langs,
        "direct_tmdb": direct_tmdb,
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


def format_runtime(minutes: int) -> str:
    if not minutes or minutes <= 0:
        return ""
    h = minutes // 60
    m = minutes % 60
    if h and m:
        return f"{h}h {m}m"
    if h:
        return f"{h}h"
    return f"{m}m"


def format_tmdb_item(item: dict, fallback_title: str, fallback_year: str = None):
    backdrop_path = item.get("backdrop_path")
    poster_path = item.get("poster_path")
    if backdrop_path:
        poster_url = f"https://image.tmdb.org/t/p/w780{backdrop_path}"
    elif poster_path:
        poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}"
    else:
        poster_url = None

    movie_title = item.get("title") or item.get("name") or fallback_title
    release_date = item.get("release_date") or item.get("first_air_date") or fallback_year or "N/A"
    rating = round(item.get("vote_average", 0), 1)
    overview = item.get("overview", "")
    if len(overview) > 320:
        overview = overview[:317] + "..."

    return {
        "id": item.get("id"),
        "media_type": item.get("media_type") or ("tv" if item.get("first_air_date") and not item.get("release_date") else "movie"),
        "title": movie_title,
        "year": release_date[:4] if len(release_date) >= 4 else release_date,
        "lang": (item.get("original_language") or "??").upper(),
        "rating": rating,
        "overview": overview,
        "poster_url": poster_url,
        "genres": "",
        "runtime": "",
        "imdb_id": None,
    }


async def enrich_with_details_and_imdb(tmdb: dict):
    """TMDB se Genre, Runtime aur imdb_id fetch karke OMDb se asli IMDb rating laata hai."""
    if not tmdb or not tmdb.get("id"):
        return tmdb

    mtype = tmdb.get("media_type", "movie")
    tid = tmdb["id"]
    url = f"https://api.themoviedb.org/3/{mtype}/{tid}"
    params = {
        "api_key": TMDB_API_KEY,
        "append_to_response": "external_ids",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=15) as resp:
                if resp.status == 200:
                    data = await resp.json()

                    # Genres (max 3 taaki line short aur clean rahe)
                    genres_list = [g.get("name") for g in data.get("genres", []) if g.get("name")]
                    if genres_list:
                        tmdb["genres"] = ", ".join(genres_list[:3])

                    # Runtime
                    runtime_min = data.get("runtime")
                    if not runtime_min and data.get("episode_run_time"):
                        runtime_min = data["episode_run_time"][0]
                    if runtime_min:
                        tmdb["runtime"] = format_runtime(int(runtime_min))

                    # IMDb ID
                    imdb_id = data.get("imdb_id") or (data.get("external_ids") or {}).get("imdb_id")
                    tmdb["imdb_id"] = imdb_id

            # OMDb API se asli IMDb rating
            if OMDB_API_KEY and tmdb.get("imdb_id"):
                omdb_url = "https://www.omdbapi.com/"
                omdb_params = {"i": tmdb["imdb_id"], "apikey": OMDB_API_KEY}
                async with session.get(omdb_url, params=omdb_params, timeout=10) as resp:
                    if resp.status == 200:
                        omdb_data = await resp.json()
                        if omdb_data.get("Response") == "True":
                            imdb_rating = omdb_data.get("imdbRating")
                            if imdb_rating and imdb_rating != "N/A":
                                tmdb["rating"] = imdb_rating
                            # Agar TMDB me runtime missing ho to OMDb runtime le lo
                            if not tmdb.get("runtime"):
                                omdb_rt = omdb_data.get("Runtime")
                                if omdb_rt and omdb_rt != "N/A":
                                    m = re.search(r'(\d+)', omdb_rt)
                                    if m:
                                        tmdb["runtime"] = format_runtime(int(m.group(1)))
    except Exception:
        pass

    return tmdb


async def fetch_tmdb_by_id(media_type: str, tmdb_id: str):
    url = f"https://api.themoviedb.org/3/{media_type}/{tmdb_id}"
    params = {"api_key": TMDB_API_KEY}
    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params) as resp:
            if resp.status == 200:
                data = await resp.json()
                data["media_type"] = media_type
                return format_tmdb_item(data, data.get("title") or data.get("name") or "Unknown")
    return None


async def fetch_tmdb_candidates(title: str, year: str = None, preferred_langs: list = None):
    preferred_langs = preferred_langs or []
    candidates = []
    seen = set()

    def add_items(items, mtype):
        for it in items:
            if it.get("media_type") == "person":
                continue
            mid = it.get("id")
            if not mid or (mtype, mid) in seen:
                continue
            seen.add((mtype, mid))
            it["media_type"] = mtype
            candidates.append(it)

    async with aiohttp.ClientSession() as session:
        # 1. Exact primary_release_year movie search
        if year:
            async with session.get("https://api.themoviedb.org/3/search/movie", params={
                "api_key": TMDB_API_KEY,
                "query": title,
                "primary_release_year": year,
                "include_adult": "false",
            }) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    exact = [i for i in data.get("results", []) if (i.get("release_date") or "").startswith(year)]
                    add_items(exact, "movie")

            # 2. Exact first_air_date_year TV search
            async with session.get("https://api.themoviedb.org/3/search/tv", params={
                "api_key": TMDB_API_KEY,
                "query": title,
                "first_air_date_year": year,
                "include_adult": "false",
            }) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    exact = [i for i in data.get("results", []) if (i.get("first_air_date") or "").startswith(year)]
                    add_items(exact, "tv")

        # 3. General multi search fallback
        async with session.get("https://api.themoviedb.org/3/search/multi", params={
            "api_key": TMDB_API_KEY,
            "query": title,
            "include_adult": "false",
        }) as resp:
            if resp.status == 200:
                data = await resp.json()
                for it in data.get("results", []):
                    mt = it.get("media_type")
                    if mt in ("movie", "tv"):
                        add_items([it], mt)

    def sort_key(it):
        rel = it.get("release_date") or it.get("first_air_date") or ""
        year_match = 1 if (year and rel.startswith(year)) else 0
        lang_match = 1 if (it.get("original_language") in preferred_langs) else 0
        hi_bonus = 1 if ("hi" in preferred_langs and it.get("original_language") == "hi") else 0
        return (year_match, lang_match, hi_bonus, it.get("popularity", 0))

    candidates.sort(key=sort_key, reverse=True)
    return [format_tmdb_item(it, title, year) for it in candidates[:5]]


def esc_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_channel_keyboard(links):
    rows = []
    for btn_text, url in links:
        rows.append([{"text": btn_text, "url": url, "style": "success"}])

    if HOW_TO_OPEN_URL and HOW_TO_OPEN_URL.startswith("http") and "your_channel" not in HOW_TO_OPEN_URL:
        rows.append([
            {"text": "📖 ʜᴏᴡ ᴛᴏ ᴏᴘᴇɴ / ᴅᴏᴡɴʟᴏᴀᴅ", "url": HOW_TO_OPEN_URL, "style": "primary"}
        ])

    return {"inline_keyboard": rows}


def build_caption(info: dict, tmdb: dict = None):
    series_line = f"▸ <b>ꜱᴇᴀꜱᴏɴ :</b> {esc_html(info['series_info'])}\n" if info["series_info"] else ""
    if tmdb:
        # Short Genre & Runtime line
        meta_parts = []
        if tmdb.get("genres"):
            meta_parts.append(esc_html(tmdb["genres"]))
        if tmdb.get("runtime"):
            meta_parts.append(esc_html(tmdb["runtime"]))
        genre_line = f"▸ <b>ɢᴇɴʀᴇ :</b> {'  |  '.join(meta_parts)}\n" if meta_parts else ""

        story_block = (
            f"\n<blockquote expandable><b>📝ꜱᴛᴏʀʏ :</b> {esc_html(tmdb['overview'])}</blockquote>\n"
            if tmdb.get("overview")
            else "\n"
        )
        return (
            f"🎬 <b>{esc_html(tmdb['title'])} ({esc_html(str(tmdb['year']))})</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"▸ <b>ʀᴀᴛɪɴɢ :</b> {esc_html(str(tmdb['rating']))}/10  |  <b>ᴀᴜᴅɪᴏ :</b> {esc_html(info['audio'])}\n"
            f"{genre_line}"
            f"{series_line}"
            f"▸ <b>Qᴜᴀʟɪᴛʏ :</b> {esc_html(info['quality'])}\n"
            f"{story_block}"
            f"\n◈ <b>ᴊᴏɪɴ ▸ {esc_html(CHANNEL_TAG)}</b>"
        )
    return (
        f"🎬 <b>{esc_html(info['title'].title())}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"▸ <b>Qᴜᴀʟɪᴛʏ :</b> {esc_html(info['quality'])}\n"
        f"{series_line}"
        f"▸ <b>ᴀᴜᴅɪᴏ :</b> {esc_html(info['audio'])}\n"
        f"\n◈ <b>ᴊᴏɪɴ ▸ {esc_html(CHANNEL_TAG)}</b>"
    )


def build_preview_keyboard(channel_kb: dict, has_alternatives: bool):
    rows = list(channel_kb["inline_keyboard"])
    if has_alternatives:
        rows.append([{"text": "🔄 Change Movie", "callback_data": "choose_movie"}])
    rows.append([
        {"text": "✅ Post to Channel", "callback_data": "confirm_post", "style": "success"},
        {"text": "❌ Cancel", "callback_data": "cancel_post", "style": "danger"},
    ])
    return {"inline_keyboard": rows}


async def send_preview_message(chat_id: int, info: dict, tmdb: dict, candidates: list, fallback_photo_id: str = None):
    if tmdb:
        tmdb = await enrich_with_details_and_imdb(tmdb)

    caption = build_caption(info, tmdb)
    channel_kb = build_channel_keyboard(info["links"])
    preview_kb = build_preview_keyboard(channel_kb, len(candidates) > 1)

    poster_bytes = await download_image(tmdb["poster_url"]) if tmdb else None
    saved_file_id = fallback_photo_id

    if poster_bytes:
        res = await tg_bot_api("sendPhoto", {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb,
        }, photo_bytes=poster_bytes)
        if res.get("ok"):
            saved_file_id = res["result"]["photo"][-1]["file_id"]
    elif fallback_photo_id:
        await tg_bot_api("sendPhoto", {
            "chat_id": chat_id,
            "photo": fallback_photo_id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb,
        })
    else:
        await tg_bot_api("sendMessage", {
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "reply_markup": preview_kb,
            "disable_web_page_preview": True,
        })

    PENDING_POSTS[ADMIN_ID] = {
        "photo_id": saved_file_id,
        "fallback_photo_id": fallback_photo_id,
        "caption": caption,
        "kb": channel_kb,
        "title": tmdb["title"] if tmdb else info["title"],
        "info": info,
        "candidates": candidates,
    }


async def build_and_send_preview(client, message, combined_text: str, fallback_photo_id: str = None):
    status_msg = await message.reply_text("⏳ **Poster aur details fetch ho rahi hain...**")

    info = extract_movie_details(combined_text)
    if not info["links"]:
        return await status_msg.edit_text("❌ Forward kiye message me koi valid link nahi mila.")

    candidates = []
    tmdb = None
    if info["direct_tmdb"]:
        mtype, mid = info["direct_tmdb"]
        tmdb = await fetch_tmdb_by_id(mtype, mid)
        if tmdb:
            candidates = [tmdb]
    else:
        candidates = await fetch_tmdb_candidates(info["title"], info["year"], info["preferred_langs"])
        if candidates:
            tmdb = candidates[0]

    await send_preview_message(message.chat.id, info, tmdb, candidates, fallback_photo_id)
    await status_msg.delete()


@app.on_message(filters.command("start") & filters.private)
async def start_cmd(client, message):
    await message.reply_text(
        "👋 **Auto-Poster Pro Ready!**\n\n"
        "• **Single Quality:** FileUp bot se message direct forward karein.\n"
        "• **Multi-Quality (480p/720p/1080p):** Pehle `/batch` likhein, teeno messages forward karein, aur `/done` bhejein.\n"
        "• **Exact Movie Guarantee:** Message me TMDB link bhi saath bhej sakte hain (e.g. `themoviedb.org/movie/12345`)."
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

    if data == "choose_movie":
        post = PENDING_POSTS.get(ADMIN_ID)
        if not post or not post.get("candidates"):
            return await callback_query.answer("⚠️ Koi aur option nahi mila.", show_alert=True)
        rows = []
        for idx, c in enumerate(post["candidates"]):
            label = f"{c['title']} ({c['year']}) • {c['lang']}"
            if len(label) > 60:
                label = label[:57] + "..."
            rows.append([{"text": label, "callback_data": f"pick_movie:{idx}"}])
        rows.append([{"text": "⬅️ Back", "callback_data": "back_preview"}])
        await tg_bot_api("editMessageReplyMarkup", {
            "chat_id": callback_query.message.chat.id,
            "message_id": callback_query.message.id,
            "reply_markup": {"inline_keyboard": rows},
        })
        return await callback_query.answer("Sahi movie select karein 👇", show_alert=False)

    if data == "back_preview":
        post = PENDING_POSTS.get(ADMIN_ID)
        if not post:
            return await callback_query.answer("⚠️ Preview expire ho gaya hai.", show_alert=True)
        preview_kb = build_preview_keyboard(post["kb"], len(post.get("candidates", [])) > 1)
        await tg_bot_api("editMessageReplyMarkup", {
            "chat_id": callback_query.message.chat.id,
            "message_id": callback_query.message.id,
            "reply_markup": preview_kb,
        })
        return await callback_query.answer()

    if data.startswith("pick_movie:"):
        post = PENDING_POSTS.get(ADMIN_ID)
        if not post:
            return await callback_query.answer("⚠️ Preview expire ho gaya hai.", show_alert=True)
        idx = int(data.split(":")[1])
        candidates = post.get("candidates", [])
        if idx >= len(candidates):
            return await callback_query.answer("⚠️ Invalid option.", show_alert=True)
        selected = candidates[idx]
        await callback_query.answer(f"✅ Switched to {selected['title']} ({selected['year']})", show_alert=False)
        await callback_query.message.delete()
        await send_preview_message(
            callback_query.message.chat.id,
            post["info"],
            selected,
            candidates,
            post.get("fallback_photo_id"),
        )
        return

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
                "reply_markup": post["kb"],
            })
        else:
            res = await tg_bot_api("sendMessage", {
                "chat_id": CHANNEL_ID,
                "text": post["caption"],
                "parse_mode": "HTML",
                "reply_markup": post["kb"],
                "disable_web_page_preview": True,
            })

        if res.get("ok"):
            await tg_bot_api("editMessageReplyMarkup", {
                "chat_id": callback_query.message.chat.id,
                "message_id": callback_query.message.id,
                "reply_markup": post["kb"],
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
