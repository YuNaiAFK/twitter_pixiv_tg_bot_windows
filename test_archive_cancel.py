"""Offline regression checks for parallel EH archive cancellation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

import bot


class ParallelArchiveCancellationTests(TestCase):
    def test_cancelled_before_first_byte_does_not_report_expired(self):
        stop = Event()
        stop.set()
        with TemporaryDirectory() as folder, patch.object(bot.httpx, "Client") as client:
            written = bot._download_archive_parallel(
                {}, "https://example.invalid/archive", Path(folder) / "archive.zip",
                1024, 2, stop, None, 1)
        self.assertEqual(written, 0)
        client.assert_not_called()

    def test_uncancelled_zero_byte_download_still_fails(self):
        with (TemporaryDirectory() as folder,
              patch.object(bot.httpx, "Client", side_effect=OSError("offline")),
              self.assertRaises(bot.ehentai.EhentaiError)):
            bot._download_archive_parallel(
                {}, "https://example.invalid/archive", Path(folder) / "archive.zip",
                1024, 2, Event(), None, 1)
