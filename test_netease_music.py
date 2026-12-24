import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS
import httpx
from telegram.error import BadRequest
import netease_music as music


class MusicTests(unittest.IsolatedAsyncioTestCase):
    def test_links(self):
        for path in ("/#/song?id=123", "/m/song?id=123&userid=4", "/song/123"):
            self.assertEqual(music.parse(music.BASE + path), ("song", "123"))
        for url in ("https://t.me/music", "https://music.163.com.evil/song?id=1",
                    music.BASE + "/user/home?id=2", music.BASE + "/song?id=abc"):
            self.assertIsNone(music.parse(url))

    async def test_short_redirect(self):
        for dest, expected in [(music.BASE+"/playlist?id=3", ("playlist","3")), ("http://localhost/", None)]:
            transport = httpx.MockTransport(lambda req: httpx.Response(302, headers={"Location": dest}))
            async with httpx.AsyncClient(transport=transport) as client:
                self.assertEqual(await music.resolve(client, music.parse("https://163cn.tv/abc")), expected)

    async def test_mixed_message(self):
        import bot
        msg = NS(text="https://t.me/channel https://music.163.com/#/song?id=1 https://music.163.com/song?id=1 https://music.163.com/song?id=2",
                 chat=NS(type="private"), chat_id=3, reply_photo=AsyncMock(side_effect=BadRequest("cover")), reply_text=AsyncMock())
        with (patch.object(bot, "user_is_allowed", return_value=True),
              patch.object(bot, "apply_cooldown", return_value=0),
              patch.object(music, "card", AsyncMock(return_value=("info","cover"))) as card):
            await bot.handle_message(NS(effective_message=msg,effective_user=NS(id=3)),None)
            self.assertEqual([call.args[1] for call in card.await_args_list],[("song","1"),("song","2")])
            self.assertEqual(msg.reply_text.await_count,2)
