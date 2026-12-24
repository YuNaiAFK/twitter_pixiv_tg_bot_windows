import ast
import os
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch


class EHPrivateAccessTests(unittest.TestCase):
    def test_private_requires_admin_or_explicit_id_and_groups_are_unchanged(self):
        tree = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf-8-sig"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "eh_chat_allowed")
        ns = {"os": os, "AUTHORIZATION": SimpleNamespace(eh_private_users={5}), "user_is_admin": lambda uid: uid == 1}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<eh-access>", "exec"), ns)
        allowed = ns["eh_chat_allowed"]
        with patch.dict(os.environ, {"EH_PRIVATE_USER_IDS": " 2, 4 "}):
            self.assertTrue(allowed(1, "private"))
            self.assertTrue(allowed(2, "private"))
            self.assertTrue(allowed(5, "private"))
            self.assertFalse(allowed(3, "private"))
            for chat_type in ("group", "supergroup"):
                self.assertTrue(allowed(3, chat_type))
        with patch.dict(os.environ, {"EH_PRIVATE_USER_IDS": ""}):
            self.assertFalse(allowed(2, "private"))

class BatchDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_orders_unique_links_and_charges_cooldown_once(self):
        from unittest.mock import AsyncMock, Mock
        tree = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf-8-sig"))
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "handle_message")
        processed = []
        async def one(message, user, url, cooldown):
            processed.append((url, cooldown()))
        charge = Mock(return_value=0)
        ns = dict(Update=object, ContextTypes=SimpleNamespace(DEFAULT_TYPE=object),
                  extract_urls=str.split, gallery_url=lambda text: None, user_is_allowed=lambda *a: True,
                  detect_media_platform=lambda url: url.lower() in {'eh', 'pixiv', 'x'},
                  classify_link=lambda url: ('work', ''), is_parseable_kind=lambda kind: True,
                  normalize_cache_key=str.lower,
                  handle_one_link=one, handle_telegram_links=AsyncMock(), apply_cooldown=charge)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<batch>", "exec"), ns)
        update = SimpleNamespace(effective_message=SimpleNamespace(text="https://t.me/group eh pixiv EH x https://example.com"),
                                 effective_user=SimpleNamespace(id=1))
        await ns["handle_message"](update, None)
        self.assertEqual(processed, [("eh", 0), ("pixiv", 0), ("x", 0)])
        charge.assert_called_once_with(1)
        auth = Mock(side_effect=AssertionError("unsupported links must not check permissions"))
        ns["user_is_allowed"] = auth
        update.effective_message.text = "https://t.me/+invite https://t.me/channel/1 https://example.com https://music.163.com/song?id=347230 https://163cn.tv/abc"
        await ns["handle_message"](update, None)
        auth.assert_not_called()
        charge.assert_called_once_with(1)
