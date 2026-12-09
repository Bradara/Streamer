# -*- coding: utf-8 -*-
"""Book reader windows for Kodi (text books and comics)."""
import hashlib
import os
import urllib.parse
import zipfile

import xbmcgui
import xbmcvfs

from .. import kodi
from . import formats
from .progress import Progress

# Remote / keyboard actions
NEXT_ACTIONS = (2, 4, 6, 14)        # right, down, page down, next item
PREV_ACTIONS = (1, 3, 5, 15)        # left, up, page up, previous item
MENU_ACTIONS = (7, 11, 117)         # select (OK), info, context menu
CLOSE_ACTIONS = (9, 10, 13, 92)     # parent dir, previous menu, stop, back

THEMES = [  # (background, text)
    ("FF121212", "FFDCDCDC"),   # dark
    ("FFF4ECD8", "FF4A3B2A"),   # sepia
    ("FFFFFFFF", "FF141414"),   # light
]
FONT_CONTROLS = (101, 102, 103)  # small / medium / large textbox in the skin XML
PARA_INDENT = "  "     # two em-spaces; paginate() reserves room for them


def open_book(path):
    kind = formats.book_type(path)
    progress = Progress(kodi.db_path())
    try:
        if kind == "text":
            dialog = xbmcgui.DialogProgressBG()
            dialog.create("Streamer", "Отваряне на книгата…")
            try:
                book = formats.parse_text_book(path)
            finally:
                dialog.close()
            if not book["text"].strip():
                kodi.notify("Книгата няма текстово съдържание")
                return
            win = TextReader("script-streamer-textreader.xml", kodi.ADDON_PATH, "Default", "1080i",
                             book=book, path=path, progress=progress)
            win.doModal()
            del win
        elif kind == "images":
            pages = ComicPages(path)
            if not pages.count:
                kodi.notify("Не намерих изображения в архива")
                return
            win = ImageReader("script-streamer-imagereader.xml", kodi.ADDON_PATH, "Default", "1080i",
                              pages=pages, path=path, progress=progress)
            win.doModal()
            del win
        else:
            kodi.notify("Този формат още не се поддържа")
    except Exception as e:
        kodi.log("open_book failed: %r" % e, error=True)
        kodi.notify("Грешка при отваряне: %s" % e)
    finally:
        progress.close()


class TextReader(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.book = kwargs["book"]
        self.path = kwargs["path"]
        self.progress = kwargs["progress"]
        self.font = min(max(kodi.setting_int("reader_font", 1), 0), 2)
        self.theme = THEMES[min(max(kodi.setting_int("reader_theme", 0), 0), 2)]
        cpl = max(kodi.setting_int("reader_cpl", 95), 30)
        lpp = max(kodi.setting_int("reader_lpp", 19), 5)
        self.pages = formats.paginate(self.book["text"], cpl, lpp)
        offset, _ = self.progress.get(self.path)
        self.page = formats.page_for_offset(self.pages, offset)

    def onInit(self):
        self.getControl(99).setColorDiffuse(self.theme[0])
        for i, cid in enumerate(FONT_CONTROLS):
            self.getControl(cid).setVisible(i == self.font)
        self.getControl(100).setLabel(self._color(self.book["title"]))
        self.show()

    def _color(self, text):
        return "[COLOR %s]%s[/COLOR]" % (self.theme[1], text)

    def show(self):
        text = self.book["text"]
        headings = self.book["headings"]
        out = []
        for start, end in self.pages[self.page]:
            line = text[start:end]
            if start in headings:
                line = "[B]%s[/B]" % line
            elif start < end and (start == 0 or text[start - 1] == "\n"):
                line = PARA_INDENT + line  # first line of a paragraph
            out.append(line)
        self.getControl(FONT_CONTROLS[self.font]).setText(self._color("\n".join(out)))
        total = len(self.pages)
        percent = 100.0 * (self.page + 1) / total
        chapter = self._chapter_title()
        info = "%s    %d / %d  (%d%%)" % (chapter, self.page + 1, total, percent)
        self.getControl(110).setLabel(self._color(info))
        self.progress.save(self.path, self.book["title"], self.pages[self.page][0][0], percent)

    def _chapter_title(self):
        start = self.pages[self.page][0][0]
        title = ""
        for t, off in self.book["chapters"]:
            if off > start + 1:
                break
            title = t
        return title[:60]

    def go(self, page):
        page = min(max(page, 0), len(self.pages) - 1)
        if page != self.page:
            self.page = page
            self.show()

    def onAction(self, action):
        aid = action.getId()
        if aid in NEXT_ACTIONS:
            self.go(self.page + 1)
        elif aid in PREV_ACTIONS:
            self.go(self.page - 1)
        elif aid in MENU_ACTIONS:
            self.menu()
        elif aid in CLOSE_ACTIONS:
            self.close()

    def menu(self):
        options = ["Съдържание", "Отиди на процент…", "Към началото", "Затвори книгата"]
        choice = xbmcgui.Dialog().contextmenu(options)
        if choice == 0:
            chapters = self.book["chapters"]
            if not chapters:
                kodi.notify("Книгата няма съдържание")
                return
            sel = xbmcgui.Dialog().select("Съдържание", [c[0] for c in chapters])
            if sel >= 0:
                self.go(formats.page_for_offset(self.pages, chapters[sel][1]))
        elif choice == 1:
            value = xbmcgui.Dialog().numeric(0, "Процент (0-100)")
            if value:
                pct = min(max(int(value), 0), 100)
                self.go(int(round(pct / 100.0 * (len(self.pages) - 1))))
        elif choice == 2:
            self.go(0)
        elif choice == 3:
            self.close()


class ComicPages(object):
    """Page images of a CBZ/CBR, extracted on demand into a cache folder."""

    def __init__(self, path):
        self.path = path
        self.cache = os.path.join(kodi.PROFILE, "cache", hashlib.md5(path.encode("utf-8")).hexdigest())
        kodi.ensure_dir(self.cache)
        self.names = []
        self.archive_url = None
        if zipfile.is_zipfile(path):  # .cbz, and .cbr files that are really zips
            self.names = formats.list_cbz_images(path)
        else:
            self._open_rar()
        self.count = len(self.names)

    def _open_rar(self):
        # Uses Kodi's archive VFS (vfs.libarchive / vfs.rar binary add-ons)
        encoded = urllib.parse.quote(self.path, safe="")
        for scheme in ("archive", "rar"):
            url = "%s://%s/" % (scheme, encoded)
            names = []
            self._walk(url, "", names)
            if names:
                self.archive_url = url
                self.names = sorted(names, key=formats._natural_key)
                return

    def _walk(self, url, prefix, out):
        try:
            dirs, files = xbmcvfs.listdir(url + prefix)
        except Exception:
            return
        for f in files:
            if f.lower().endswith(formats.IMAGE_EXT):
                out.append(prefix + f)
        for d in dirs:
            self._walk(url, prefix + d + "/", out)

    def image(self, index):
        name = self.names[index]
        ext = os.path.splitext(name)[1].lower()
        dest = os.path.join(self.cache, "%04d%s" % (index, ext))
        if not os.path.exists(dest):
            if self.archive_url:
                xbmcvfs.copy(self.archive_url + name, dest)
            else:
                with zipfile.ZipFile(self.path) as z, open(dest, "wb") as fh:
                    fh.write(z.read(name))
        return dest


class ImageReader(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.pages = kwargs["pages"]
        self.path = kwargs["path"]
        self.progress = kwargs["progress"]
        self.title = os.path.basename(self.path)
        position, _ = self.progress.get(self.path)
        self.page = min(max(position, 0), self.pages.count - 1)

    def onInit(self):
        self.show()

    def show(self):
        self.getControl(200).setImage(self.pages.image(self.page), False)
        percent = 100.0 * (self.page + 1) / self.pages.count
        self.getControl(201).setLabel("%s    %d / %d" % (self.title, self.page + 1, self.pages.count))
        self.progress.save(self.path, self.title, self.page, percent)
        # pre-extract the next page so turning is instant
        if self.page + 1 < self.pages.count:
            try:
                self.pages.image(self.page + 1)
            except Exception:
                pass

    def go(self, page):
        page = min(max(page, 0), self.pages.count - 1)
        if page != self.page:
            self.page = page
            self.show()

    def onAction(self, action):
        aid = action.getId()
        if aid in NEXT_ACTIONS:
            self.go(self.page + 1)
        elif aid in PREV_ACTIONS:
            self.go(self.page - 1)
        elif aid in MENU_ACTIONS:
            choice = xbmcgui.Dialog().contextmenu(["Отиди на страница…", "Към началото", "Затвори"])
            if choice == 0:
                value = xbmcgui.Dialog().numeric(0, "Страница (1-%d)" % self.pages.count)
                if value:
                    self.go(int(value) - 1)
            elif choice == 1:
                self.go(0)
            elif choice == 2:
                self.close()
        elif aid in CLOSE_ACTIONS:
            self.close()
