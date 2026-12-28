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

    def test_fail_closed(self):
        gallery = eh.EhentaiGallery(url="https://example.org", title="測試")
        client = Mock()
        with self.assertRaises(eh.TelegraphError):
            eh.create_telegraph_page(gallery, ["https://example.org/"+"漢"*45000], http_client=client)
        with patch.dict(os.environ, EH_READER_TOKEN=""), self.assertRaises(eh.TelegraphError):
            eh.create_telegraph_page(gallery, [], http_client=client)
        client.post.assert_not_called()
