# -*- coding: utf-8 -*-
"""Book parsing: EPUB, FB2 (+ .fb2.zip), TXT -> plain text with chapter marks and images.

Pure Python, no Kodi imports.

A parsed book is a dict:
    {'title': str, 'text': str, 'chapters': [(title, offset), ...], 'headings': set(offsets),
     'images': {offset: image_path}}
`text` uses '\n' between paragraphs; offsets are character positions in `text`.
An image is a paragraph made of the single character IMAGE_MARK; `images` maps its
offset to the extracted image file. Images are only extracted when an image folder is given.
"""
import base64
import os
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser

TEXT_FORMATS = (".epub", ".fb2", ".fb2.zip", ".txt")
IMAGE_FORMATS = (".cbz", ".cbr")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")
IMAGE_MARK = "￼"
MIN_IMAGE_BYTES = 3000  # smaller images are decorations (ornaments, bullets, logos)
XLINK = "{http://www.w3.org/1999/xlink}href"


def book_type(path):
    p = path.lower()
    if p.endswith(TEXT_FORMATS):
        return "text"
    if p.endswith(IMAGE_FORMATS):
        return "images"
    return None


class ImageStore(object):
    """Writes book images into a folder, once per source name."""

    def __init__(self, folder):
        self.folder = folder
        self.seen = {}
        if not os.path.isdir(folder):
            os.makedirs(folder)

    def save(self, key, read_bytes, ext):
        """Store an image; read_bytes() returns its data. Returns the file path or None."""
        if key in self.seen:
            return None  # same picture again (e.g. the cover page repeats the cover)
        self.seen[key] = None
        ext = ext.lower() if ext and ext.lower() in IMAGE_EXT else ".jpg"
        path = os.path.join(self.folder, "%03d%s" % (len(self.seen), ext))
        if not os.path.exists(path):
            try:
                data = read_bytes()
            except Exception:
                return None
            if len(data) < MIN_IMAGE_BYTES:
                return None
            with open(path, "wb") as fh:
                fh.write(data)
        elif os.path.getsize(path) < MIN_IMAGE_BYTES:
            return None
        self.seen[key] = path
        return path


class _Builder(object):
    """Collects paragraphs, headings and images into one text string."""

    def __init__(self, images=None):
        self.parts = []
        self.length = 0
        self.chapters = []
        self.headings = set()
        self.store = images
        self.images = {}

    def para(self, text, heading=False):
        text = re.sub(r"\s+", " ", text.replace(IMAGE_MARK, " ")).strip()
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

    def image(self, key, read_bytes, ext):
        if not self.store:
            return
        path = self.store.save(key, read_bytes, ext)
        if path:
            self.images[self.length] = path
            self._add(IMAGE_MARK)

    def _add(self, text):
        self.parts.append(text)
        self.length += len(text) + 1

    def result(self, title):
        return {
            "title": title,
            "text": "\n".join(self.parts),
            "chapters": self.chapters,
            "headings": self.headings,
            "images": self.images,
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
    def __init__(self, builder, on_image=None):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.b = builder
        self.on_image = on_image
        self.buf = []
        self.heading = False
        self.skip = 0

    def flush(self):
        if self.buf:
            self.b.para("".join(self.buf), heading=self.heading)
            self.buf = []

    def _image(self, attrs):
        a = dict(attrs)
        src = a.get("src") or a.get("xlink:href") or a.get("href")
        if src and self.on_image and not self.skip:
            self.flush()
            self.on_image(src)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in ("img", "image"):
            self._image(attrs)
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag in HEADING_TAGS:
                self.heading = True

    def handle_startendtag(self, tag, attrs):
        if tag in ("img", "image"):
            self._image(attrs)
        elif tag in BLOCK_TAGS:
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


def _ext(name):
    return posixpath.splitext(name.split("?")[0])[1]


def parse_epub(path, title="", image_dir=None):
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
        cover_id = None
        for el in opf.iter():
            name = _local(el.tag)
            if name == "item":
                manifest[el.get("id")] = (el.get("href"), el.get("media-type", ""))
                if "cover-image" in (el.get("properties") or ""):
                    cover_id = el.get("id")
            elif name == "itemref":
                spine.append(el.get("idref"))
            elif name == "meta" and el.get("name") == "cover" and not cover_id:
                cover_id = el.get("content")
            elif name == "title" and not title and el.text:
                title = el.text.strip()
        names = set(z.namelist())
        b = _Builder(ImageStore(image_dir) if image_dir else None)

        def add_image(full):
            if full in names:
                b.image(full, lambda: z.read(full), _ext(full))

        if cover_id and cover_id in manifest and manifest[cover_id][1].startswith("image/"):
            add_image(posixpath.normpath(posixpath.join(base, urllib.parse.unquote(manifest[cover_id][0]))))

        for idref in spine:
            href, mtype = manifest.get(idref, (None, ""))
            if not href or "html" not in mtype and not href.lower().endswith((".html", ".htm", ".xhtml")):
                continue
            full = posixpath.normpath(posixpath.join(base, urllib.parse.unquote(href)))
            if full not in names:
                continue
            doc_dir = posixpath.dirname(full)

            def on_image(src, doc_dir=doc_dir):
                if src.startswith(("http:", "https:", "data:")):
                    return
                add_image(posixpath.normpath(posixpath.join(doc_dir, urllib.parse.unquote(src.split("#")[0]))))

            p = _HtmlText(b, on_image)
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


def _href(el):
    for k, v in el.attrib.items():
        if k == XLINK or k.endswith("}href") or k.endswith(":href") or k == "href":
            return v
    return None


FB2_IMAGE_EXT = {"image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}


def parse_fb2_bytes(data, title="", image_dir=None):
    root = _fb2_root(data)
    b = _Builder(ImageStore(image_dir) if image_dir else None)
    binaries = {}
    for el in root:
        if _local(el.tag) == "binary" and el.get("id"):
            binaries[el.get("id")] = el
    for el in root.iter():
        if _local(el.tag) == "book-title" and not title:
            title = _all_text(el).strip()
            break

    def image(el):
        ref = (_href(el) or "").lstrip("#")
        binary = binaries.get(ref)
        if binary is None:
            return
        ext = FB2_IMAGE_EXT.get(binary.get("content-type", ""), _ext(ref) or ".jpg")
        b.image(ref, lambda: base64.b64decode(binary.text or ""), ext)

    # cover first
    for el in root.iter():
        if _local(el.tag) == "coverpage":
            for img in el:
                if _local(img.tag) == "image":
                    image(img)
            break

    def walk(el):
        for child in el:
            name = _local(child.tag)
            if name == "title":
                b.para(" ".join(_all_text(p) for p in child), heading=True)
            elif name in ("p", "v", "subtitle", "text-author"):
                b.para(_all_text(child))
                for img in child.iter():
                    if _local(img.tag) == "image":
                        image(img)
            elif name == "image":
                image(child)
            elif name in ("section", "poem", "stanza", "cite", "epigraph", "annotation"):
                walk(child)

    for body in root:
        if _local(body.tag) == "body" and body.get("name") not in ("notes", "comments"):
            walk(body)
    return b.result(title)


def parse_fb2(path, title="", image_dir=None):
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.lower().endswith(".fb2")]
            return parse_fb2_bytes(z.read(inner[0]), title, image_dir)
    with open(path, "rb") as fh:
        return parse_fb2_bytes(fh.read(), title, image_dir)


# ---------------------------------------------------------------- entry point

def parse_text_book(path, image_dir=None):
    fallback = posixpath.basename(path.replace("\\", "/"))
    p = path.lower()
    if p.endswith(".epub"):
        book = parse_epub(path, image_dir=image_dir)
    elif p.endswith((".fb2", ".fb2.zip")):
        book = parse_fb2(path, image_dir=image_dir)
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
    An image paragraph (IMAGE_MARK) always gets a page of its own: [(pos, pos + 1)].
    """
    pages = []
    current = []

    def add_line(ln):
        if not current and ln[0] == ln[1]:
            return  # no blank line at top of a page
        current.append(ln)
        if len(current) >= lines_per_page:
            pages.append(current[:])
            del current[:]

    pos = 0
    for para in text.split("\n"):
        if para == IMAGE_MARK:
            if current:
                pages.append(current[:])
                del current[:]
            pages.append([(pos, pos + 1)])
        elif not para:
            add_line((pos, pos))
        else:
            start = end = None
            limit = chars_per_line - indent
            for m in re.finditer(r"\S+", para):
                ws, we = pos + m.start(), pos + m.end()
                # hard split words longer than a line
                while we - ws > limit:
                    if start is not None:
                        add_line((start, end))
                    add_line((ws, ws + limit))
                    start = end = None
                    ws += limit
                    limit = chars_per_line
                if start is None:
                    start, end = ws, we
                elif we - start > limit:
                    add_line((start, end))
                    start, end = ws, we
                    limit = chars_per_line
                else:
                    end = we
            if start is not None:
                add_line((start, end))
        pos += len(para) + 1
    if current:
        pages.append(current[:])
    return pages or [[(0, 0)]]


def is_image_page(text, page):
    s, e = page[0]
    return e - s == 1 and text[s] == IMAGE_MARK


def page_text(text, page):
    """Plain text of a page (for reading aloud)."""
    if is_image_page(text, page):
        return ""
    out, prev_end = [], None
    for s, e in page:
        if s == e:
            continue
        # lines of the same paragraph are joined with a space
        out.append((" " if prev_end is not None and "\n" not in text[prev_end:s] else "\n") + text[s:e])
        prev_end = e
    return "".join(out).strip()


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
