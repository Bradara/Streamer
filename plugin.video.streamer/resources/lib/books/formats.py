# -*- coding: utf-8 -*-
"""Book parsing: EPUB, FB2 (+ .fb2.zip), TXT -> plain text with chapter marks.

Pure Python, no Kodi imports.

A parsed book is a dict:
    {'title': str, 'text': str, 'chapters': [(title, offset), ...], 'headings': set(offsets)}
`text` uses '\n' between paragraphs; offsets are character positions in `text`.
"""
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser

TEXT_FORMATS = (".epub", ".fb2", ".fb2.zip", ".txt")
IMAGE_FORMATS = (".cbz", ".cbr")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")


def book_type(path):
    p = path.lower()
    if p.endswith(TEXT_FORMATS):
        return "text"
    if p.endswith(IMAGE_FORMATS):
        return "images"
    return None


class _Builder(object):
    """Collects paragraphs and headings into one text string."""

    def __init__(self):
        self.parts = []
        self.length = 0
        self.chapters = []
        self.headings = set()

    def para(self, text, heading=False):
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return
        if heading:
            # blank line before a heading (except at the very start)
            if self.parts and self.parts[-1] != "":
                self._add("")
            self.chapters.append((text[:80], self.length))
            self.headings.add(self.length)
        self._add(text)
        if heading:
            self._add("")

    def _add(self, text):
        self.parts.append(text)
        self.length += len(text) + 1

    def result(self, title):
        return {
            "title": title,
            "text": "\n".join(self.parts),
            "chapters": self.chapters,
            "headings": self.headings,
        }


# ---------------------------------------------------------------- TXT

def decode_bytes(data):
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def parse_txt(data, title=""):
    text = decode_bytes(data).replace("\r\n", "\n").replace("\r", "\n")
    b = _Builder()
    # Many txt books hard-wrap lines; join lines inside a paragraph (blank line = new paragraph)
    blocks = re.split(r"\n\s*\n", text)
    if len(blocks) < 3:  # no blank lines: treat every line as a paragraph
        blocks = text.split("\n")
    for block in blocks:
        b.para(block.replace("\n", " "))
    return b.result(title)


# ---------------------------------------------------------------- EPUB

BLOCK_TAGS = {"p", "div", "br", "li", "tr", "blockquote", "section", "article",
              "h1", "h2", "h3", "h4", "h5", "h6", "title", "dt", "dd", "pre", "hr"}
HEADING_TAGS = {"h1", "h2", "h3"}
SKIP_TAGS = {"script", "style", "head"}


class _HtmlText(HTMLParser):
    def __init__(self, builder):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.b = builder
        self.buf = []
        self.heading = False
        self.skip = 0

    def flush(self):
        if self.buf:
            self.b.para("".join(self.buf), heading=self.heading)
            self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag in HEADING_TAGS:
                self.heading = True

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.flush()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag in HEADING_TAGS:
                self.heading = False

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def close(self):
        HTMLParser.close(self)
        self.flush()


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_epub(path, title=""):
    with zipfile.ZipFile(path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf_path = None
        for el in container.iter():
            if _local(el.tag) == "rootfile":
                opf_path = el.get("full-path")
                break
        opf = ET.fromstring(z.read(opf_path))
        base = posixpath.dirname(opf_path)
        manifest = {}
        spine = []
        for el in opf.iter():
            name = _local(el.tag)
            if name == "item":
                manifest[el.get("id")] = (el.get("href"), el.get("media-type", ""))
            elif name == "itemref":
                spine.append(el.get("idref"))
            elif name == "title" and not title and el.text:
                title = el.text.strip()
        b = _Builder()
        names = set(z.namelist())
        for idref in spine:
            href, mtype = manifest.get(idref, (None, ""))
            if not href or "html" not in mtype and not href.lower().endswith((".html", ".htm", ".xhtml")):
                continue
            full = posixpath.normpath(posixpath.join(base, urllib.parse.unquote(href)))
            if full not in names:
                continue
            p = _HtmlText(b)
            p.feed(decode_bytes(z.read(full)))
            p.close()
    return b.result(title)


# ---------------------------------------------------------------- FB2

def _fb2_root(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        # Unsupported declared encoding: decode ourselves and drop the declaration
        m = re.search(rb'encoding=["\']([\w-]+)["\']', data[:200])
        enc = m.group(1).decode() if m else "utf-8"
        text = data.decode(enc, "replace")
        text = re.sub(r"^<\?xml[^>]*\?>", "", text.lstrip("﻿").lstrip())
        return ET.fromstring(text)


def _all_text(el):
    return "".join(el.itertext())


def parse_fb2_bytes(data, title=""):
    root = _fb2_root(data)
    b = _Builder()
    for el in root.iter():
        if _local(el.tag) == "book-title" and not title:
            title = _all_text(el).strip()
            break

    def walk(el):
        for child in el:
            name = _local(child.tag)
            if name == "title":
                b.para(" ".join(_all_text(p) for p in child), heading=True)
            elif name in ("p", "v", "subtitle", "text-author"):
                b.para(_all_text(child))
            elif name in ("section", "poem", "stanza", "cite", "epigraph", "annotation"):
                walk(child)
            elif name == "empty-line":
                pass

    for body in root:
        if _local(body.tag) == "body" and body.get("name") not in ("notes", "comments"):
            walk(body)
    return b.result(title)


def parse_fb2(path, title=""):
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.lower().endswith(".fb2")]
            return parse_fb2_bytes(z.read(inner[0]), title)
    with open(path, "rb") as fh:
        return parse_fb2_bytes(fh.read(), title)


# ---------------------------------------------------------------- entry point

def parse_text_book(path):
    fallback = posixpath.basename(path.replace("\\", "/"))
    p = path.lower()
    if p.endswith(".epub"):
        book = parse_epub(path)
    elif p.endswith((".fb2", ".fb2.zip")):
        book = parse_fb2(path)
    else:
        with open(path, "rb") as fh:
            book = parse_txt(fh.read())
    book["title"] = book["title"] or fallback
    return book


def list_cbz_images(path):
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(IMAGE_EXT) and not n.startswith("__MACOSX")]
    return sorted(names, key=_natural_key)


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ---------------------------------------------------------------- pagination

def paginate(text, chars_per_line, lines_per_page, indent=2):
    """Split text into pages of whole lines.

    Returns a list of pages; each page is a list of (start, end) character ranges, one per line.
    Blank lines are kept as (pos, pos) except at the top of a page.
    The first line of each paragraph is `indent` characters shorter (room for an indent).
    """
    lines = []
    pos = 0
    for para in text.split("\n"):
        if not para:
            lines.append((pos, pos))
        else:
            start = end = None
            limit = chars_per_line - indent
            for m in re.finditer(r"\S+", para):
                ws, we = pos + m.start(), pos + m.end()
                # hard split words longer than a line
                while we - ws > limit:
                    if start is not None:
                        lines.append((start, end))
                    lines.append((ws, ws + limit))
                    start = end = None
                    ws += limit
                    limit = chars_per_line
                if start is None:
                    start, end = ws, we
                elif we - start > limit:
                    lines.append((start, end))
                    start, end = ws, we
                    limit = chars_per_line
                else:
                    end = we
            if start is not None:
                lines.append((start, end))
        pos += len(para) + 1

    pages = []
    current = []
    for ln in lines:
        if not current and ln[0] == ln[1]:
            continue  # no blank line at top of a page
        current.append(ln)
        if len(current) >= lines_per_page:
            pages.append(current)
            current = []
    if current:
        pages.append(current)
    return pages or [[(0, 0)]]


def page_for_offset(pages, offset):
    """Index of the page that contains character offset."""
    lo, hi = 0, len(pages) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if pages[mid][0][0] <= offset:
            lo = mid
        else:
            hi = mid - 1
    return lo
