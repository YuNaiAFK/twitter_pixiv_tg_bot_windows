"""網易雲公開作品資訊；只查詢中繼資料，不取用音訊。"""
import asyncio
import html
import re
from urllib.parse import urlsplit, parse_qs, urljoin

import httpx
from telegram.error import BadRequest

BASE = "https://music.163.com"
LABEL = {"song": "單曲", "album": "專輯", "playlist": "歌單"}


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
        match = re.fullmatch(r"/(?:m/)?(song|album|playlist)(?:/([0-9]+))?/?", u.path)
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


async def card(client, ref):
    kind, number = ref
    path = {"song": f"song/detail/?id={number}&ids=[{number}]",
            "playlist": f"playlist/detail?id={number}&limit=1",
            "album": f"album/{number}"}[kind]
    response = await client.get(BASE + "/api/" + path)
    response.raise_for_status()
    data = response.json()
    item = data["songs"][0] if kind == "song" else data.get("result") or data[kind]
    if str(item["id"]) != number or not item.get("name"):
        raise ValueError("作品資訊不符")
    title = html.escape(item["name"][:150])
    url = f"{BASE}/{kind}?id={number}"
    lines = [f'<b>{title}</b>', f'網易雲音樂 · {LABEL[kind]}']
    if kind == "playlist":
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


async def send(message, ref, seen):
    try:
        async with asyncio.timeout(18), httpx.AsyncClient(
                timeout=7, headers={"Referer": BASE + "/", "User-Agent": "Mozilla/5.0"}) as client:
            target = await resolve(client, ref)
            if not target or target in seen:
                return
            seen.add(target)
            text, cover = await card(client, target)
    except (TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        await message.reply_text("暫時無法取得網易雲音樂作品資訊，請稍後再試。")
        return
    if cover:
        try:
            await message.reply_photo(photo=cover, caption=text, parse_mode="HTML")
            return
        except BadRequest:
            pass
    await message.reply_text(text, parse_mode="HTML", disable_web_page_preview=True)
