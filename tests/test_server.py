import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import server
from goodnotes.handwriting import strokes_to_image


class GoodnotesMcpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "test.goodnotes"

    def _create(self, title="Test"):
        result = server.create_notebook(title=title, template="blank", color="white", pages=1, path=str(self.out))
        info = json.loads(result)
        self.assertEqual(info["title"], title)
        self.assertEqual(len(info["pages"]), 1)
        return info

    def test_create_notebook(self):
        self._create("Mein Notizbuch")
        self.assertTrue(self.out.exists())

    def test_add_text_and_read(self):
        self._create("Text Notiz")
        result = server.add_text(path=str(self.out), page_number=1, text="Hallo MCP", x=60, y=60, width=250, font_size=24, bold=True)
        data = json.loads(result)
        self.assertEqual(data["problems"], [])
        read = server.read_page(path=str(self.out), page_number=1)
        self.assertIn("Hallo MCP", read)

    def test_add_stroke_and_read(self):
        self._create("Stift Notiz")
        result = server.add_stroke(
            path=str(self.out),
            page_number=1,
            commands=[["M", 60, 100], ["L", 200, 50], ["Q", 100, 80, 150, 120]],
            color=[0.0, 0.0, 0.0, 1.0],
            thickness=1.5,
        )
        data = json.loads(result)
        self.assertEqual(data["problems"], [])
        read = server.read_page(path=str(self.out), page_number=1)
        self.assertIn("[stroke]", read)

    def test_add_page(self):
        self._create("Seiten Notiz")
        result = server.add_page(path=str(self.out), title="Neue Seite", template="blank", color="white")
        data = json.loads(result)
        self.assertEqual(len(data["pages"]), 2)

    def test_read_page_out_of_range(self):
        self._create("Rand Notiz")
        read = server.read_page(path=str(self.out), page_number=99)
        self.assertIn("out of range", read)

    def test_save_notebook(self):
        self._create("Speichern Notiz")
        save = json.loads(server.save_notebook(path=str(self.out)))
        self.assertEqual(save["problems"], [])

    def test_share_file(self):
        self._create("Share Notiz")
        old_dir = server.SHARE_DIR
        server.SHARE_DIR = Path(self.tmp.name) / "shared"
        self.addCleanup(setattr, server, "SHARE_DIR", old_dir)
        data = json.loads(server.share_file(path=str(self.out)))
        self.assertEqual(data["name"], "test.goodnotes")
        self.assertEqual(data["expires_in_seconds"], server.SHARE_TTL_SECONDS)
        self.assertIn(f"/files/{data['file_id']}", data["url"])
        hosted = server.SHARE_DIR / f"{data['file_id']}.goodnotes"
        self.assertTrue(hosted.exists())
        server._delete_share(data["file_id"])
        self.assertFalse(hosted.exists())


    def test_strokes_to_image(self):
        png = strokes_to_image([("M", (60.0, 100.0)), ("L", (200.0, 50.0)), ("Q", (100.0, 80.0), (150.0, 120.0))])
        self.assertTrue(png[:8] == b"\x89PNG\r\n\x1a\n")
        img = Image.open(io.BytesIO(png))
        self.assertEqual(max(img.size), 1600)

    def test_recognize_handwriting_requires_input(self):
        with self.assertRaises(ValueError):
            server.recognize_handwriting()

    def test_add_text_with_font(self):
        self._create("Font Notiz")
        server.add_text(path=str(self.out), page_number=1, text="Hallo MCP", x=60, y=60, width=250, font_size=24, bold=True, font="Caveat")
        read = server.read_page(path=str(self.out), page_number=1)
        self.assertIn("Hallo MCP", read)


if __name__ == "__main__":
    unittest.main()
