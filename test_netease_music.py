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
              patch.object(music, "folders", return_value=()),
              patch.object(music, "card", AsyncMock(return_value=("info","cover"))) as card):
            await bot.handle_message(NS(effective_message=msg,effective_user=NS(id=3)),None)
            self.assertEqual([call.args[1] for call in card.await_args_list],[("song","1"),("song","2")])
            self.assertEqual(msg.reply_text.await_count,2)

    async def test_commands_and_private_audio(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as root:
            app = Mock()
            music.register(app, dict(CACHE_FILE=Path(root)/"cache", user_is_allowed=lambda *a:True))
            command, choose, inline = [call.args[0].callback for call in app.add_handler.call_args_list]
            msg = NS(chat_id=12, chat=NS(type="private"), text="/bindmusic 1", reply_text=AsyncMock(),
                     reply_audio=AsyncMock(), edit_text=AsyncMock(),
                     reply_to_message=NS(audio=NS(file_id="mine"),from_user=NS(id=1)))
            user = NS(id=1)
            update = NS(effective_message=msg,effective_user=user)
            await command(update,NS(args=["1"]))
            db=Path(root)/"netease-private.sqlite3"
            self.assertIsNone(music.library(db,2,"1"))
            msg.text="/search test"
            with patch.object(music,"search",AsyncMock(return_value=([("1","Title","Artist")],5))):
                query = NS(query="test", offset="", from_user=user, answer=AsyncMock())
                await inline(NS(inline_query=query), NS(bot=NS(username="example_bot")))
                result = query.answer.await_args.args[0][0]
                self.assertEqual(result.type, "article")
                self.assertEqual(result.reply_markup.inline_keyboard[0][1].url,"https://t.me/example_bot?start=1")
                self.assertEqual(query.answer.await_args.kwargs["next_offset"], "1")
                await command(update, NS(args=["test"]))
                keyboard=msg.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
                q=NS(data=keyboard[1][0].callback_data,answer=AsyncMock())
                update.callback_query=q
                user.id=2
                await choose(update,None)
                msg.edit_text.assert_not_awaited()
                user.id=1
                await choose(update,None)
                msg.edit_text.assert_awaited_once()
                q.data=keyboard[0][0].callback_data
                await choose(update,None)
                self.assertEqual(msg.reply_audio.await_args.kwargs["audio"],"mine")
                with patch.object(music,"time",NS(monotonic=lambda:float("inf"))):
                    await choose(update,None)
                msg.reply_audio.assert_awaited_once()
            msg.chat.type="group"
            with patch.object(music,"card",AsyncMock(return_value=("info",None))):
                await music.send(msg,("song","1"),set(),owner=1,db=db)
            msg.reply_audio.assert_awaited_once()
            msg.chat.type="private"
            msg.text="/rmcache 1"
            await command(update,NS(args=["1"]))
            self.assertEqual(music.library(db,1),0)

    async def test_disk_delivery_and_isolation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db = root / "bot.sqlite3"
            private, shared = music.folders(root / "music_library", 1, True)
            private.mkdir(parents=True)
            shared.mkdir()
            file = private / "42.mp3"
            file.write_bytes(b"fixture")
            sent = []
            async def receive(**kw):
                sent.append((kw.get("audio") or kw["document"]).input_file_content.read())
            msg = NS(chat=NS(type="private"), reply_audio=receive, reply_document=receive,
                     reply_text=AsyncMock(), reply_photo=AsyncMock())
            ref = ("song","42")
            with patch.object(music,"lookup",AsyncMock(return_value={"name":"Test","artists":[{"name":"Artist"}]})) as lookup:
                await music.send(msg,ref,set(),owner=1,db=db)
                lookup.assert_not_awaited()
                await music.send(msg,ref,set(),owner=1,db=db,limit=1)
                msg.reply_text.assert_awaited_once()
                with patch.object(music,"card",AsyncMock(return_value=("info",None))):
                    await music.send(msg,ref,set(),owner=2,db=db)
                    msg.chat.type = "supergroup"
                    await music.send(msg,ref,set(),owner=1,db=db)
                    self.assertEqual(sent,[b"fixture"])
                    (shared / "Artist - Test.flac").write_bytes(b"shared")
                    await music.send(msg,ref,set(),owner=1,db=db)
                    self.assertEqual(sent,[b"fixture",b"shared"])
                    (shared / "Test - Artist.wav").write_bytes(b"other")
                    await music.send(msg,ref,set(),owner=1,db=db)
                    self.assertEqual(len(sent),2)
                self.assertEqual(file.read_bytes(),b"fixture")
