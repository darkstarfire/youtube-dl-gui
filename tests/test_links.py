"""Contains test cases for the links.py module."""

import sys
import unittest
from pathlib import Path

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.links import extract_links, get_targets, is_url, normalize


class TestLinks(unittest.TestCase):
    def test_is_url(self):
        for url in ("https://site/a", "HTTP://site", "http://127.0.0.1:80/a?b=c"):
            self.assertTrue(is_url(url), url)
        for text in ("", "site", "ytsearch:a", "file:///a", "https://", "http://["):
            self.assertFalse(is_url(text), text)
        self.assertFalse(is_url("https://site/a b"))

    def test_separators(self):
        expected = ["https://a.com/1", "https://b.com/2", "http://c.com/3"]
        for separator in (
            "\n",
            "\r\n",
            " ",
            "\t",
            ", ",
            ",",
            ";",
            "",
            "\n\n \0",
            " | ",
        ):
            with self.subTest(separator=separator):
                self.assertEqual(extract_links(separator.join(expected)), expected)

    def test_links_inside_a_text(self):
        self.assertEqual(
            extract_links(
                "See <https://a.com/1>, (https://b.com/x_(y)). Or [http://c]"
            ),
            ["https://a.com/1", "https://b.com/x_(y)", "http://c"],
        )

    def test_link_inside_other_link(self):
        for url in (
            "https://web.archive.org/web/2020/https://site.com/a",
            "https://site.com/?url=https://other.com/a",
        ):
            self.assertEqual(extract_links(url), [url])

    def test_duplicates(self):
        self.assertEqual(
            extract_links("https://a.com/X HTTPS://A.com/X https://a.com/x"),
            ["https://a.com/X", "https://a.com/x"],
        )

    def test_missing_scheme(self):
        self.assertEqual(normalize("www.site.com/a"), "https://www.site.com/a")
        self.assertEqual(normalize("youtu.be/abc"), "https://youtu.be/abc")
        for text in ("and/or", "file.mp4", "-x", "ytsearch:a", "C:/a.com/b"):
            self.assertEqual(normalize(text), "", text)

    def test_targets(self):
        """What the user writes can also be a search."""
        self.assertEqual(get_targets(" ytsearch:two  words "), ["ytsearch:two words"])
        self.assertEqual(get_targets("see https://a.com/1"), ["https://a.com/1"])
        for text in ("", "  ", "-x", "--exec rm"):
            self.assertEqual(get_targets(text), [], text)


if __name__ == "__main__":
    unittest.main()
