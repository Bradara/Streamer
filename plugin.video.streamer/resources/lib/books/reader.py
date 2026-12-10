# -*- coding: utf-8 -*-
"""Book reader windows for Kodi (text books with images, comics) and reading aloud."""
import hashlib
import os
import threading
import urllib.parse
import zipfile

import xbmc
import xbmcgui
import xbmcvfs

from .. import kodi
from . import formats
from .progress import Progress

# Remote / keyboard actions
NEXT_ACTIONS = (2, 4, 6, 14)        # right, down, page down, next item
PREV_ACTIONS = (1, 3, 5, 15)        # left, up, page up, previous item
MENU_ACTIONS = (7, 11, 117)         # select (OK), info, context menu
CLOSE_ACTIONS = (9, 10, 92)         # parent dir, previous menu, back
PLAY_ACTIONS = (12, 68, 79, 229)    # pause, play, player play, play/pause
STOP_ACTIONS = (13,)                # stop

THEMES = [  # (background, text)
    ("FF121212", "FFDCDCDC"),   # dark
    ("FFF4ECD8", "FF4A3B2A"),   # sepia
    ("FFFFFFFF", "FF141414"),   # light
]
# textbox ids per font size (small / medium / large) for the left and right page
TEXT_IDS = ((101, 102, 103), (111, 112, 113))
IMAGE_IDS = (201, 211)
DIVIDER_ID = 120
PARA_INDENT = "\u2003\u2003"     # two em-spaces; paginate() reserves room for them

# page areas (x, width) at 1080p
SINGLE = ((110, 1700),)
DOUBLE = ((70, 860), (990, 860))
TOP, HEIGHT = 80, 920


def open_book(path):
    kind = formats.book_type(path)
    progress = Progress(kodi.db_path())
    try:
        if kind == "text":
            dialog = xbmcgui.DialogProgressBG()
            dialog.create("Streamer", "Отваряне на книгата…")
            try:
                image_dir = os.path.join(kodi.PROFILE, "cache", "img_" + hashlib.md5(path.encode("utf-8")).hexdigest())
                book = formats.parse_text_book(path, image_dir=image_dir)
            finally:
                dialog.close()
            if not book["text"].strip():
                kodi.notify("Книгата няма текстово съдържание")
                return
            win = TextReader("script-streamer-textreader.xml", kodi.ADDON_PATH, "Default", "1080i",
                             book=book, path=path, progress=progress)
            win.doModal()
            win.stop_narration()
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
        self.text = self.book["text"]
        self.font = min(max(kodi.setting_int("reader_font", 1), 0), 2)
        self.theme = THEMES[min(max(kodi.setting_int("reader_theme", 0), 0), 2)]
        self.two = kodi.setting_int("reader_layout", 1) == 1
        self.step = 2 if self.two else 1
        if self.two:
            cpl = max(kodi.setting_int("reader_cpl2", 45), 20)
        else:
            cpl = max(kodi.setting_int("reader_cpl", 95), 30)
        lpp = max(kodi.setting_int("reader_lpp", 19), 5)
        self.pages = formats.paginate(self.text, cpl, lpp)
        offset, _ = self.progress.get(self.path)
        self.page = self._spread_start(formats.page_for_offset(self.pages, offset))
        self.narrator = None
        self.lock = threading.RLock()

    # ------------------------------------------------------------ layout

    def _spread_start(self, page):
        page = min(max(page, 0), len(self.pages) - 1)
        return page - page % self.step

    def onInit(self):
        self.getControl(99).setColorDiffuse(self.theme[0])
        self.getControl(100).setLabel(self._color(self.book["title"]))
        areas = DOUBLE if self.two else SINGLE
        for slot in range(2):
            used = slot < len(areas)
            x, w = areas[slot] if used else (0, 10)
            for cid in TEXT_IDS[slot] + (IMAGE_IDS[slot],):
                ctl = self.getControl(cid)
                ctl.setPosition(x, TOP)
                ctl.setWidth(w)
                ctl.setVisible(False)
        self.getControl(DIVIDER_ID).setVisible(self.two)
        self.show()

    def _color(self, text):
        return "[COLOR %s]%s[/COLOR]" % (self.theme[1], text)

    def _render_slot(self, slot, index):
        textbox_id = TEXT_IDS[slot][self.font]
        for cid in TEXT_IDS[slot]:
            if cid != textbox_id:
                self.getControl(cid).setVisible(False)
        textbox = self.getControl(textbox_id)
        image = self.getControl(IMAGE_IDS[slot])
        if index >= len(self.pages):
            textbox.setVisible(False)
            image.setVisible(False)
            return
        page = self.pages[index]
        if formats.is_image_page(self.text, page):
            textbox.setVisible(False)
            image.setImage(self.book["images"].get(page[0][0], ""), False)
            image.setVisible(True)
            return
        image.setVisible(False)
        out = []
        for start, end in page:
            line = self.text[start:end]
            if start in self.book["headings"]:
                line = "[B]%s[/B]" % line
            elif start < end and (start == 0 or self.text[start - 1] == "\n"):
                line = PARA_INDENT + line  # first line of a paragraph
            out.append(line)
        textbox.setText(self._color("\n".join(out)))
        textbox.setVisible(True)

    def show(self):
        with self.lock:
            for slot in range(self.step):
                self._render_slot(slot, self.page + slot)
            total = len(self.pages)
            last = min(self.page + self.step, total)
            percent = 100.0 * last / total
            nums = "%d-%d" % (self.page + 1, last) if last > self.page + 1 else "%d" % (self.page + 1)
            reading = "    [B][ЧЕТЕ НА ГЛАС][/B]" if self.narrator and self.narrator.is_alive() else ""
            info = "%s    %s / %d  (%d%%)%s" % (self._chapter_title(), nums, total, percent, reading)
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

    def go(self, page, from_narrator=False):
        with self.lock:
            page = self._spread_start(page)
            if page == self.page:
                return
            self.page = page
            self.show()
        if self.narrator and not from_narrator:
            self.narrator.jump(page)  # manual page turn: continue reading from here

    # ------------------------------------------------------------ input

    def onAction(self, action):
        aid = action.getId()
        if aid in NEXT_ACTIONS:
            self.go(self.page + self.step)
        elif aid in PREV_ACTIONS:
            self.go(self.page - self.step)
        elif aid in MENU_ACTIONS:
            self.menu()
        elif aid in PLAY_ACTIONS:
            if self.narrator and self.narrator.is_alive():
                self.narrator.toggle_pause()
            else:
                self.start_narration()
        elif aid in STOP_ACTIONS:
            if self.narrator and self.narrator.is_alive():
                self.stop_narration()
            else:
                self.close()
        elif aid in CLOSE_ACTIONS:
            self.close()

    def menu(self):
        reading = self.narrator is not None and self.narrator.is_alive()
        options = ["Спри четенето на глас" if reading else "Чети на глас",
                   "Съдържание", "Отиди на процент…", "Към началото", "Затвори книгата"]
        choice = xbmcgui.Dialog().contextmenu(options)
        if choice == 0:
            self.stop_narration() if reading else self.start_narration()
        elif choice == 1:
            chapters = self.book["chapters"]
            if not chapters:
                kodi.notify("Книгата няма съдържание")
                return
            sel = xbmcgui.Dialog().select("Съдържание", [c[0] for c in chapters])
            if sel >= 0:
                self.go(formats.page_for_offset(self.pages, chapters[sel][1]))
        elif choice == 2:
            value = xbmcgui.Dialog().numeric(0, "Процент (0-100)")
            if value:
                pct = min(max(int(value), 0), 100)
                self.go(int(round(pct / 100.0 * (len(self.pages) - 1))))
        elif choice == 3:
            self.go(0)
        elif choice == 4:
            self.close()

    # ------------------------------------------------------------ reading aloud

    def start_narration(self):
        self.stop_narration()
        self.narrator = Narrator(self)
        self.narrator.start()
        self.show()

    def stop_narration(self):
        if self.narrator:
            self.narrator.stop()
            self.narrator.join(5)
            self.narrator = None
            try:
                self.show()
            except RuntimeError:
                pass  # window already closed


class Narrator(threading.Thread):
    """Reads the pages aloud and turns the pages as it goes.

    Bulgarian text is read by BGMTTS (on a computer in the home network) when chosen in the settings; everything
    else, and Bulgarian when that computer does not answer, by Edge TTS.
    """

    def __init__(self, reader):
        threading.Thread.__init__(self)
        self.daemon = True
        self.reader = reader
        self.pages = reader.pages
        self.text = reader.text
        self.next_page = reader.page
        self.stopped = threading.Event()
        self.jumped = threading.Event()
        self.player = xbmc.Player()
        self.monitor = xbmc.Monitor()
        self.current_file = None
        self.cache = kodi.ensure_dir(os.path.join(kodi.PROFILE, "cache", "tts"))
        self.engine, self.voice, self.rate = self._voice_settings()
        self.prefetch = {}

    def _voice_settings(self):
        from ..tts import bgmtts, edge
        lang = ["auto", "bg", "ru", "en"][min(max(kodi.setting_int("tts_lang", 0), 0), 3)]
        if lang == "auto":
            lang = edge.detect_language(self.text)
        rate = kodi.setting_int("tts_rate", 0)
        if lang == "bg" and kodi.setting_int("tts_engine", 0) == 1:
            index = min(max(kodi.setting_int("bgmtts_voice", 0), 0), len(bgmtts.VOICES) - 1)
            return "bgmtts", bgmtts.VOICES[index][0], rate
        gender = 1 if kodi.setting_int("tts_gender", 0) == 1 else 0
        return "edge", edge.VOICES[lang][gender], rate

    def _fall_back_to_edge(self, error):
        """The BGMTTS computer does not answer: go on with Edge's Bulgarian voice."""
        from ..tts import edge
        kodi.log("bgmtts failed, using Edge: %r" % error, error=True)
        kodi.notify("BGMTTS не отговаря, чете гласът на Edge")
        gender = 1 if kodi.setting_int("tts_gender", 0) == 1 else 0
        self.engine, self.voice = "edge", edge.VOICES["bg"][gender]

    # control from the UI thread
    def stop(self):
        self.stopped.set()
        if self.current_file and self._is_ours():
            self.player.stop()

    def jump(self, page):
        self.next_page = page
        self.jumped.set()
        if self.current_file and self._is_ours():
            self.player.stop()

    def toggle_pause(self):
        if self._is_ours():
            self.player.pause()

    def _is_ours(self):
        try:
            return self.player.isPlayingAudio() and self.player.getPlayingFile() == self.current_file
        except RuntimeError:
            return False

    # worker
    def _audio_file(self, index):
        """Synthesize page `index` (cached on disk). Returns the audio path or None for empty pages."""
        from ..tts import bgmtts, edge
        text = formats.page_text(self.text, self.pages[index])
        if not text:
            return None
        engine, voice = self.engine, self.voice
        key = hashlib.md5(("%s|%s|%s|%s" % (engine, voice, self.rate, text)).encode("utf-8")).hexdigest()
        path = os.path.join(self.cache, key + (".wav" if engine == "bgmtts" else ".mp3"))
        if not os.path.exists(path):
            if engine == "bgmtts":
                try:
                    audio = bgmtts.synthesize(text, kodi.setting("bgmtts_server"), voice, self.rate)
                except Exception as e:
                    if self.engine == "bgmtts":
                        self._fall_back_to_edge(e)
                    return self._audio_file(index)
            else:
                audio = edge.synthesize(text, voice, self.rate)
            part = "%s.%d.part" % (path, threading.current_thread().ident or 0)
            with open(part, "wb") as fh:
                fh.write(audio)
            os.replace(part, path)
        return path

    def _prefetch(self, index):
        if index >= len(self.pages) or index in self.prefetch:
            return

        def work():
            try:
                self._audio_file(index)
            except Exception as e:
                kodi.log("tts prefetch failed: %r" % e)

        t = threading.Thread(target=work)
        t.daemon = True
        self.prefetch[index] = t
        t.start()

    def _wait_playback(self):
        # wait for start (up to 10 s), then until it ends, we are stopped, or the user turned a page
        for _ in range(100):
            if self._is_ours() or self.stopped.is_set() or self.jumped.is_set():
                break
            self.monitor.waitForAbort(0.1)
        while self._is_ours() and not self.stopped.is_set() and not self.jumped.is_set():
            if self.monitor.waitForAbort(0.2):
                self.stopped.set()

    def run(self):
        self._clean_cache()
        index = self.next_page
        if self.engine == "bgmtts":
            kodi.notify("BGMTTS подготвя четенето...")  # the first page takes a few seconds on the computer
        try:
            while not self.stopped.is_set() and index < len(self.pages):
                self.jumped.clear()
                # keep the visible spread in step with the page being read
                if self.reader._spread_start(index) != self.reader.page:
                    self.reader.go(index, from_narrator=True)
                prefetch = self.prefetch.pop(index, None)
                if prefetch:
                    prefetch.join()
                path = self._audio_file(index)
                self._prefetch(index + 1)
                if path and not self.stopped.is_set() and not self.jumped.is_set():
                    self.current_file = path
                    li = xbmcgui.ListItem(self.reader.book["title"])
                    li.getMusicInfoTag().setTitle(self.reader.book["title"])
                    self.player.play(path, li)
                    self._wait_playback()
                if self.jumped.is_set():
                    index = self.next_page
                    self.prefetch.clear()
                else:
                    index += 1
        except Exception as e:
            kodi.log("narration failed: %r" % e, error=True)
            kodi.notify("Четенето на глас спря: %s" % e)
        finally:
            self.current_file = None
            if not self.stopped.is_set():
                try:
                    self.reader.show()  # drop the "reading" marker
                except Exception:
                    pass

    def _clean_cache(self):
        """Keep the TTS cache small: drop files older than two days."""
        import time
        limit = time.time() - 2 * 86400
        for name in os.listdir(self.cache):
            full = os.path.join(self.cache, name)
            try:
                if os.path.getmtime(full) < limit:
                    os.remove(full)
            except OSError:
                pass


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
