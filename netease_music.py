"""網易雲公開作品資訊；音訊僅取自使用者提供的曲庫。"""
import asyncio
import unicodedata
import secrets
import sqlite3
import time
from collections import OrderedDict
from contextlib import closing
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import html
import re
from urllib.parse import urlsplit, parse_qs, urljoin

import httpx
from telegram.error import BadRequest

BASE = "https://music.163.com"
LABEL = {"song": "單曲", "album": "專輯", "playlist": "歌單", "program": "電台節目"}


def parse(url):
    try:
        u = urlsplit(url)
        if u.scheme not in ("http", "https"):
            return None
        if u.netloc.lower() in ("163cn.tv", "163cn.link") and re.fullmatch(r"/[a-zA-Z0-9_-]{2,64}/?", u.path):
            return "short", "https://" + u.netloc.lower() + u.path
        if u.netloc.lower() not in ("music.163.com", "y.music.163.com", "m.music.163.com"):
            return None
        if u.fragment.startswith("/"):
            u = urlsplit(u.fragment)
        match = re.fullmatch(r"/(?:m/)?(song|album|playlist|program)(?:/([0-9]+))?/?", u.path)
        if match:
            number = match[2] or parse_qs(u.query).get("id", [""])[0]
            if re.fullmatch(r"[1-9][0-9]{0,18}", number):
                return match[1], number
    except ValueError:
        pass
    return None


async def resolve(client, ref):
    for _ in range(3):
        if not ref or ref[0] != "short":
            break
        async with client.stream("GET", ref[1], follow_redirects=False) as response:
            if not response.is_redirect:
                return None
            ref = parse(urljoin(ref[1], response.headers["location"]))
    return ref if ref and ref[0] in LABEL else None


async def lookup(client, ref):
    kind, number = ref
    path = {"program": f"dj/program/detail?id={number}", "song": f"song/detail/?id={number}&ids=[{number}]",
            "playlist": f"playlist/detail?id={number}&limit=1",
            "album": f"album/{number}"}[kind]
    response = await client.get(BASE + "/api/" + path)
    response.raise_for_status()
    data = response.json()
    item = data["songs"][0] if kind == "song" else data.get("result") or data[kind]
    if str(item["id"]) != number or not item.get("name"):
        raise ValueError("作品資訊不符")
    return item


async def card(client, ref, item=None):
    kind, number = ref
    if item is None:
        item = await lookup(client, ref)
    title = html.escape(item["name"][:150])
    url = f"{BASE}/{kind}?id={number}"
    lines = [f'<b>{title}</b>', f'網易雲音樂 · {LABEL[kind]}']
    if kind == "program":
        lines.append("主持人：" + html.escape(item["dj"]["nickname"][:100]))
    elif kind == "playlist":
        lines.append("建立者：" + html.escape(item["creator"]["nickname"][:100]))
    else:
        artists = item.get("artists") or [item["artist"]]
        lines.append("歌手：" + html.escape("、".join(a["name"] for a in artists)[:160]))
    if kind == "song":
        album = item["album"]
        if album.get("name"):
            lines.append("專輯：" + html.escape(album["name"][:150]))
        if item.get("duration"):
            minutes, seconds = divmod(int(item["duration"]) // 1000, 60)
            lines.append(f"時長：{minutes}:{seconds:02d}")
    elif count := item.get("trackCount") or item.get("size"):
        lines.append(f"曲目：{int(count)} 首")
    picture = (item.get("album") or item).get("picUrl") or item.get("coverImgUrl") or ""
    cover = picture.replace("http://", "https://", 1) if re.fullmatch(
        r"https?://p[0-9]+\.music\.126\.net/[^?#\s]+", picture) else None
    lines.append(f'\n<a href="{url}">在網易雲音樂開啟</a>')
    return "\n".join(lines), cover


LOOKUP_ERRORS = (TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError)


FORMATS = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".alac"}


def folders(root, uid, private):
    if private and uid:
        yield root / str(uid)
    yield root / "shared"


def tracks(folder):
    # Never follow a link out of a user's library or into another user's directory.
    if not folder.is_dir() or folder.resolve() != folder.absolute():
        return
    for path in folder.iterdir():
        if (path.suffix.lower() in FORMATS and not path.is_symlink()
                and path.is_file() and path.stat().st_size):
            yield path


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def find_track(dirs, number, item=None):
    if item is not None:
        artist = "、".join(a["name"] for a in item["artists"])
        names = {normalized(f"{artist} - {item['name']}"), normalized(f"{item['name']} - {artist}")}
    for directory in dirs:
        matches = []
        for path in tracks(directory):
            if item is None:
                match = path.stem == number or path.stem.startswith(number + " - ")
            else:
                match = normalized(path.stem) in names
            if match:
                matches.append(path)
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


async def deliver_file(message, path, number, limit):
    from telegram import InputFile
    if path.stat().st_size > limit:
        return await message.reply_text("曲庫中的檔案超過目前 Telegram 上傳限制。")
    caption = f"{BASE}/song?id={number}"
    # Stream the existing file; no separate download, temp copy or persistent Telegram cache.
    with path.open("rb") as stream:
        if path.suffix.lower() in (".mp3", ".m4a"):
            try:
                return await message.reply_audio(
                    audio=InputFile(stream, filename=path.name, read_file_handle=False),
                    caption=caption, write_timeout=180)
            except BadRequest:
                stream.seek(0)
        return await message.reply_document(
            document=InputFile(stream, filename=path.name, read_file_handle=False),
            caption=caption, write_timeout=180)


async def send(message, ref, seen, *, owner=None, db=None, limit=50_000_000):
    try:
        async with httpx.AsyncClient(
                timeout=7, headers={"Referer": BASE + "/", "User-Agent": "Mozilla/5.0"}) as client:
            target = await asyncio.wait_for(resolve(client, ref), 18)
            if not target or target in seen:
                return
            seen.add(target)
            item = None
            if db is not None and owner and target[0] == "song":
                number = target[1]
                private = message.chat.type == "private"
                audio = library(db, owner, number) if private else None
                if audio:
                    try:
                        return await message.reply_audio(audio=audio, caption=f"{BASE}/song?id={number}")
                    except BadRequest:
                        pass
                dirs = tuple(folders(db.parent / "music_library", owner, private))
                path = await asyncio.to_thread(find_track, dirs, number)
                if not path and any(d.is_dir() for d in dirs):
                    item = await lookup(client, target)
                    path = await asyncio.to_thread(find_track, dirs, number, item)
                if path:
                    return await deliver_file(message, path, number, limit)
            text, cover = await card(client, target, item)
    except TimeoutError:
        return await message.reply_text("網易雲音樂查詢逾時，請稍後再試。")
    except OSError:
        return await message.reply_text("本機曲庫目前無法讀取，請稍後再試。")
    except LOOKUP_ERRORS:
        await message.reply_text("暫時無法取得網易雲音樂作品資訊，請稍後再試。")
        return
    if cover:
        try:
            await message.reply_photo(photo=cover, caption=text, parse_mode="HTML")
            return
        except BadRequest:
            pass
    await message.reply_text(text, parse_mode="HTML", disable_web_page_preview=True)


def library(path, user_id, song_id=None, *, save=None, remove=False):
    """Only Telegram file IDs explicitly bound by the owner in a private chat."""
    if not path.exists() and not save:
        return 0 if song_id is None else None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS songs (owner INTEGER, song TEXT, file TEXT, PRIMARY KEY(owner,song))")
        if song_id is None:
            return db.execute("SELECT COUNT(*) FROM songs WHERE owner=?", (user_id,)).fetchone()[0]
        key = (user_id, song_id)
        if save:
            db.execute("INSERT OR REPLACE INTO songs VALUES (?,?,?)", (*key, save))
        elif remove:
            return db.execute("DELETE FROM songs WHERE owner=? AND song=?", key).rowcount
        row = db.execute("SELECT file FROM songs WHERE owner=? AND song=?", key).fetchone()
        return row[0] if row else None


async def search(words, page):
    async with httpx.AsyncClient(timeout=8, headers={"Referer": BASE + "/"}) as client:
        response = await client.get(BASE + "/api/search/get/web",
                                    params={"s": words, "type": 1, "limit": 5, "offset": page * 5})
        response.raise_for_status()
        result = response.json()["result"]
        rows = [(str(s["id"]), s["name"][:65], "、".join(a["name"] for a in s["artists"])[:65])
                for s in result.get("songs", [])[:5]]
        return rows, min(5, (int(result.get("songCount", len(rows))) + 4) // 5)


def render(words, rows, page, pages, key):
    lines = [f"網易雲音樂 · {words}（{page+1}/{pages}）"]
    numbers = []
    for i, (sid, title, artists) in enumerate(rows, 1):
        lines.append(f"{i}. {title} — {artists}")
        numbers.append(InlineKeyboardButton(str(i), callback_data=f"nm:{key}:s{sid}"))
    nav = [InlineKeyboardButton(label, callback_data=f"nm:{key}:p{n}")
           for n, label in ((page-1, "上一頁"), (page+1, "下一頁")) if 0 <= n < pages]
    return "\n".join(lines), InlineKeyboardMarkup([numbers] + ([nav] if nav else []))


def register(app, runtime):
    from telegram.ext import CommandHandler, CallbackQueryHandler
    db = runtime["CACHE_FILE"].with_name("netease-private.sqlite3")
    sessions = OrderedDict()

    def allowed(msg, uid):
        return runtime["user_is_allowed"](uid, msg.chat_id, msg.chat.type)

    async def deliver(msg, uid, ref):
        await send(msg, ref, set(), owner=uid, db=db, limit=runtime.get("upload_limit_bytes", lambda: 50_000_000)())

    async def command(update, context):
        msg, uid = update.effective_message, update.effective_user.id
        if not allowed(msg, uid):
            return
        cmd = msg.text.split()[0].split("@")[0].lower()
        if cmd == "/about":
            return await msg.reply_text(
                "網易雲音樂 · /music ID 點歌、/netease 關鍵字、/search 搜尋、/program 節目ID。\n"
                "只傳送已提供的曲庫檔案，找不到時顯示原站連結。私聊 /musicstatus 查看曲庫。")
        words = " ".join(context.args).strip()[:100]
        ref = parse(words)
        if re.fullmatch(r"[1-9][0-9]{0,18}", words):
            ref = ("program" if cmd == "/program" else "song", words)
        if cmd in ("/bindmusic", "/rmcache", "/musicstatus"):
            if msg.chat.type != "private":
                return
            if cmd == "/musicstatus":
                root = db.parent / "music_library"
                counts = await asyncio.to_thread(lambda: [sum(1 for _ in tracks(d)) for d in folders(root, uid, True)])
                return await msg.reply_text(f"私人曲庫：{counts[0]} 個檔案，另有 {library(db, uid)} 筆綁定。共享曲庫：{counts[1]} 個檔案。")
            if not ref or ref[0] != "song":
                return await msg.reply_text(f"請輸入 {cmd} 單曲ID")
            if cmd == "/rmcache":
                removed = library(db, uid, ref[1], remove=True)
                return await msg.reply_text("已解除綁定。" if removed else "私人曲庫沒有這首歌。")
            source = msg.reply_to_message
            if not source or not source.audio or not source.from_user or source.from_user.id != uid:
                return await msg.reply_text("請回覆自己上傳的音訊，輸入 /bindmusic 單曲ID。")
            library(db, uid, ref[1], save=source.audio.file_id)
            return await msg.reply_text(f"已綁定單曲 {ref[1]}，僅供你在私聊取用。")
        if cmd == "/program" and (not ref or ref[0] != "program"):
            return await msg.reply_text("用法：/program 節目ID")
        if ref and cmd != "/search":
            return await deliver(msg, uid, ref)
        if not words:
            return await msg.reply_text("用法：/music 單曲ID、/netease 關鍵字、/search 關鍵字")
        try:
            rows, pages = await search(words, 0)
        except LOOKUP_ERRORS:
            return await msg.reply_text("網易雲搜尋暫時無法使用。")
        if not rows:
            return await msg.reply_text("查無歌曲，請換個關鍵字。")
        if cmd != "/search":
            return await deliver(msg, uid, ("song", rows[0][0]))
        key = secrets.token_hex(6)
        text, keyboard = render(words, rows, 0, pages, key)
        sessions[key] = (time.monotonic()+600, uid, msg.chat_id, words)
        while len(sessions) > 1024:
            sessions.popitem(last=False)
        await msg.reply_text(text, reply_markup=keyboard)

    async def choose(update, context):
        q, uid, msg = update.callback_query, update.effective_user.id, update.effective_message
        _, key, action = q.data.split(":")
        entry = sessions.get(key)
        if not entry or time.monotonic() >= entry[0]:
            sessions.pop(key, None)
            return await q.answer("搜尋已過期，請重新搜尋。", show_alert=True)
        if not msg or entry[1:3] != (uid, msg.chat_id) or not allowed(msg, uid):
            return await q.answer("只有搜尋者可以操作。", show_alert=True)
        await q.answer()
        if action.startswith("s"):
            return await deliver(msg, uid, ("song", action[1:]))
        page = int(action[1:])
        try:
            rows, pages = await search(entry[3], page)
            if rows:
                text, keyboard = render(entry[3], rows, page, pages, key)
                await msg.edit_text(text, reply_markup=keyboard)
            else:
                await msg.reply_text("沒有更多結果。")
        except LOOKUP_ERRORS:
            await msg.reply_text("暫時無法翻頁，請稍後再試。")
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise

    from telegram import InlineQueryResultArticle, InputTextMessageContent
    from telegram.ext import InlineQueryHandler

    async def inline(update, context):
        query = update.inline_query
        uid = query.from_user.id
        # Inline results may be shared to any chat. Never include a private file ID.
        if not runtime["user_is_allowed"](uid, uid, "private"):
            return await query.answer([], is_personal=True, cache_time=0)
        words = query.query.strip()[:100]
        if not words or words.lower() == "help":
            hint = "在機器人名稱後輸入歌名或歌手，選擇歌曲即可分享連結。"
            return await query.answer([InlineQueryResultArticle(
                id="help", title="網易雲音樂 · 搜尋說明", description=hint,
                input_message_content=InputTextMessageContent(hint))], is_personal=True, cache_time=0)
        page = int(query.offset) if query.offset in ("1","2","3","4") else 0
        try:
            rows, pages = await asyncio.wait_for(search(words, page), 6)
        except LOOKUP_ERRORS:
            return await query.answer([], is_personal=True, cache_time=0)
        articles = []
        for sid, title, artists in rows:
            if not re.fullmatch(r"[1-9][0-9]{0,18}", sid):
                continue
            url = f"{BASE}/song?id={sid}"
            buttons = [[InlineKeyboardButton("網易雲音樂", url=url),
                        InlineKeyboardButton("私聊點歌", url=f"https://t.me/{context.bot.username}?start={sid}")]]
            articles.append(InlineQueryResultArticle(
                id=sid, title=title, description=artists,
                input_message_content=InputTextMessageContent(f"{title} — {artists}\n{url}"),
                reply_markup=InlineKeyboardMarkup(buttons)))
        await query.answer(articles, is_personal=True, cache_time=30,
                           next_offset=str(page+1) if articles and page+1 < pages else "")

    app.add_handler(CommandHandler(["about", "music", "netease", "search", "program", "bindmusic", "rmcache", "musicstatus"], command))
    app.add_handler(CallbackQueryHandler(choose, pattern=r"^nm:[0-9a-f]{12}:(?:s[0-9]{1,19}|p[0-4])$"))
    app.add_handler(InlineQueryHandler(inline))
