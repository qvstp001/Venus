"""Offline probes for p115client 0.0.9.8.6. No constructor, login, or transport."""
import os
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

# The SDK creates a per-user cache on import. Isolate it from real accounts.
with TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, USERPROFILE=home):
    from p115client.client import P115OpenClient
    from p115client.tool.attr import normalize_attr


class ReuseChecks(unittest.IsolatedAsyncioTestCase):
    async def test_directory_page(self):
        client = SimpleNamespace(request=AsyncMock(return_value={"data": []}))
        page = {"cid": "9007199254740993", "limit": 50, "offset": 100, "record_open_time": 0}
        await P115OpenClient.fs_files(client, page, async_=True)
        sent = client.request.await_args.kwargs
        self.assertTrue(sent["url"].endswith("/open/ufile/files"))
        self.assertTrue(sent["async_"])
        self.assertEqual({k: sent["params"][k] for k in page}, page)

    def test_two_file_formats_keep_large_ids(self):
        fid = "9007199254740993"
        pid = "9007199254740995"
        name = "晨光.S01E02.mkv"
        for row in [
            dict(fid=fid, pid=pid, fn=name, fc="1", fs="4096", pc="example"),
            dict(file_id=fid, parent_id=pid, file_name=name, file_category="1",
                 file_size="4096", pick_code="example"),
        ]:
            with self.subTest(row=row):
                item = normalize_attr(row, simple=True, parse_int=False)
                self.assertFalse(item["is_dir"])
                self.assertEqual((item["id"], item["parent_id"]), (fid, pid))
                self.assertEqual((item["name"], int(item["size"])), (name, 4096))
                self.assertEqual(item["pickcode"], "example")

    def test_folder_without_pickcode(self):
        folder = normalize_attr(dict(fid="42", pid="0", fn="电影", fc="0"), simple=True)
        self.assertTrue(folder["is_dir"])
        self.assertNotIn("pickcode", folder)

    def test_search_scope(self):
        client = SimpleNamespace(request=Mock())
        P115OpenClient.fs_search(client, {"cid": "42", "search_value": "晨光"})
        params = client.request.call_args.kwargs["params"]
        self.assertEqual((params["cid"], params["search_value"]), ("42", "晨光"))

    def test_playback_modes(self):
        client = SimpleNamespace(request=Mock())
        for mode in (0, 1):
            P115OpenClient.fs_video(client, "example", local=mode, user_agent="VenusTest")
            sent = client.request.call_args.kwargs
            self.assertTrue(sent["url"].endswith("/open/video/play"))
            self.assertEqual(sent["params"], {"pick_code": "example", "local": mode})
            self.assertEqual(sent["headers"]["user-agent"], "VenusTest")


if __name__ == "__main__":
    unittest.main(verbosity=2)
