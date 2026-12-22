import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import bot


class RetryControls(unittest.IsolatedAsyncioTestCase):
    async def test_old_prompt_cannot_clear_new_keyboard(self):
        order = []

        async def clear(**kwargs):
            order.append("clear")

        async def answer(*args):
            await asyncio.sleep(0.01)

        status = NS(chat_id=42, edit_text=AsyncMock(), edit_reply_markup=clear)

        async def wait():
            choice = await bot.request_r2_retry_decision(status, 1, 1)
            order.append(choice)

        with patch.object(bot, "_pending_r2_decisions", {}), patch.object(bot, "user_is_allowed", return_value=True):
            task = asyncio.create_task(wait())
            await asyncio.sleep(0)
            key = next(iter(bot._pending_r2_decisions))
            query = NS(data=f"eh|r2|{key}|retry", answer=answer)
            await bot.handle_r2_retry_decision(NS(callback_query=query, effective_message=status, effective_user=NS(id=1)))
            await asyncio.wait_for(task, 1)
            self.assertEqual(order, ["clear", "retry"])
            self.assertFalse(bot._pending_r2_decisions)
