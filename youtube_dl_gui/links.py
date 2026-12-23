"""yt-dlg module to find the links in the text written by the user.

This module does not depend on wx.

"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

# Two links without a separator. The links inside of other link, e.g. ?url=https://...
# or web.archive.org/web/2020/https://..., are after a symbol
_JOINED_LINKS_RE = re.compile(r"(?<=[\w,;])(?=https?://)", re.IGNORECASE)
# The user can forget the scheme: www.site.com or site.com/video
_NO_SCHEME_RE = re.compile(r"(www\.[\w-]+\.|([\w-]+\.)+[a-z]{2,}/)\S+", re.IGNORECASE)
_PAIRS = {")": "(", "]": "[", "}": "{", ">": "<"}


def is_url(text: str) -> bool:
    """Return True if the text is only one link."""
    if re.search(r"\s", text):
        return False

    try:
        parts = urlsplit(text)
        return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def _clean(text: str) -> str:
    """Remove the punctuation around the link."""
    text = text.lstrip("<([{\"'`")

    while text:
        last = text[-1]

        # A link can have parentheses
        if last in ",;.\"'`" or (
            last in _PAIRS and text.count(last) > text.count(_PAIRS[last])
        ):
            text = text[:-1]
        else:
            break

    return text


def normalize(text: str) -> str:
    """Return the link or an empty string if it's not valid."""
    text = _clean(text)

    if _NO_SCHEME_RE.fullmatch(text):
        text = f"https://{text}"

    if not is_url(text):
        return ""

    # Only these parts are case insensitive
    parts = urlsplit(text)
    netloc = parts.netloc if "@" in parts.netloc else parts.netloc.lower()
    end = text[text.index("://") + 3 + len(parts.netloc) :]
    return f"{parts.scheme.lower()}://{netloc}{end}"


def extract_links(text: str) -> list[str]:
    """Return the links of the text in the same order, without duplicates."""
    links = (
        normalize(link)
        for word in text.replace("\0", " ").split()
        for link in _JOINED_LINKS_RE.split(word)
    )
    return list(dict.fromkeys(link for link in links if link))


def get_targets(text: str) -> list[str]:
    """Return what to download: the links or, if there are none, the whole text.

    The CLI Backend also accepts searches, e.g. "ytsearch:name", and some IDs.

    """
    text = " ".join(text.split())
    links = extract_links(text)

    if links or not text or text.startswith("-"):
        return links

    return [text]
