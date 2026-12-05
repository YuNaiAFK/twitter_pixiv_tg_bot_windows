"""Tests for the Windows cache command using isolated state."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import bot


class CacheCommandTests(IsolatedAsyncioTestCase):
    async def test_clear_invalidates_memory_as_well_as_disk(self):
        with TemporaryDirectory() as folder:
            temp = Path(folder)
            parse_file = temp / "parse.json"
            parse_file.write_text("{}")
            parse = SimpleNamespace(entries={"old": {}}, hits=2, misses=3, path=parse_file)
            regenerate = {"old": {}}
            cookies = {"old": {}}
            message = SimpleNamespace(reply_text=AsyncMock())
            with (patch.object(bot, "CACHE_DIR", temp / "downloads"),
                  patch.object(bot, "ARCHIVE_CACHE_DIR", temp / "archives"),
                  patch.object(bot, "PARSE_CACHE", parse),
                  patch.object(bot, "_regenerate_cache", regenerate),
                  patch.object(bot.ehentai, "_cookie_header_cache", cookies)):
                await bot.cache_command(SimpleNamespace(effective_message=message),
                                        SimpleNamespace(args=["clear"]))
            self.assertFalse(parse_file.exists())
            self.assertEqual((parse.entries, regenerate, cookies), ({}, {}, {}))
            self.assertEqual((parse.hits, parse.misses), (0, 0))
            message.reply_text.assert_awaited_once()
