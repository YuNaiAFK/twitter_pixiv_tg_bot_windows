import os
import unittest
from unittest.mock import Mock, patch

import ehentai as eh


@patch.dict(os.environ, EH_READER_URL="https://reader.example", EH_READER_TOKEN="s"*40)
class ReaderTest(unittest.TestCase):
    def test_publish_edit_verify(self):
        gallery = eh.EhentaiGallery(url="https://example.org", title="標題", title_jpn="日本語")
        client = Mock()
        key = "a"*32
        client.post.return_value.json.return_value = {"ok": True, "result": {"path": key}}
        urls = ["https://img.example/1.jpg"]
        page = eh.create_telegraph_page(gallery, urls, http_client=client)
        client.post.assert_called_once()
        self.assertEqual(client.post.call_args.args[0], "https://reader.example/createPage")
        self.assertNotIn("s"*40, repr(page))
        self.assertIn("日本語", client.post.call_args.kwargs["data"]["content"])
        self.assertEqual(page, eh.edit_telegraph_page(page, gallery, urls, http_client=client))
        self.assertEqual(client.post.call_args.args[0], "https://reader.example/editPage/"+key)
        client.get.return_value.status_code = 200
        client.get.return_value.text = '<img src="https://img.example/1.jpg">'
        self.assertEqual(eh.telegraph_page_images(key, reader=True, http_client=client), urls)
        client.get.assert_called_once_with(page.url)

    def test_shared_image_preserves_both_pages(self):
        client = Mock()
        client.get.return_value.status_code = 200
        urls = ["https://img.example/1.jpg", "https://img.example/2.jpg"]
        ordered = urls + urls[:1]
        client.get.return_value.text = "".join(f'<img src="{url}">' for url in ordered)
        self.assertEqual(eh.telegraph_page_images("a"*32, reader=True, http_client=client), ordered)

    def test_instant_view_only_for_reader(self):
        from urllib.parse import parse_qs, urlsplit
        page = "https://reader.example/" + "a"*32
        with patch.dict(os.environ, EH_READER_IV_RHASH="test123"):
            link = urlsplit(eh.instant_view_url(page))
            self.assertEqual((link.netloc, link.path), ("t.me", "/iv"))
            self.assertEqual(parse_qs(link.query), {"url": [page], "rhash": ["test123"]})
            for other in ("https://telegra.ph/old", page + "?key=x", page.replace(".example", ".example.org")):
                self.assertFalse(eh.instant_view_url(other))
        for value in ("", "bad&url=x"):
            with patch.dict(os.environ, EH_READER_IV_RHASH=value):
                self.assertFalse(eh.instant_view_url(page))

    @patch.dict(os.environ, EH_READER_MINI_APP="@Reader_bot")
    def test_mini_app_link(self):
        key = "b"*32
        page = "https://reader.example/" + key
        self.assertEqual(eh.mini_app_url(page), "https://t.me/Reader_bot?startapp=" + key)
        for other in ("https://telegra.ph/old", page+"?token=x", page.replace(".example", ".example.org")):
            self.assertEqual(eh.mini_app_url(other), "")
        for value in ("", "bad?query", "other/bot"):
            with patch.dict(os.environ, EH_READER_MINI_APP=value):
                self.assertEqual(eh.mini_app_url(page), "")

    def test_fail_closed(self):
        gallery = eh.EhentaiGallery(url="https://example.org", title="測試")
        client = Mock()
        with self.assertRaises(eh.TelegraphError):
            eh.create_telegraph_page(gallery, ["https://example.org/"+"漢"*45000], http_client=client)
        with patch.dict(os.environ, EH_READER_TOKEN=""), self.assertRaises(eh.TelegraphError):
            eh.create_telegraph_page(gallery, [], http_client=client)
        client.post.assert_not_called()
