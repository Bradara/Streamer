# -*- coding: utf-8 -*-
"""Subtitles from a folder on this computer for Stremio on the TV in the same home network:

    python -m stremio.subserver [folder] [port]        (default port: 7001;
                                                        default folder: F:\\Subtitles, on Linux ~/Subtitles)

    python -m stremio.subserver --install [folder] [port]    start when the user logs in, and start now
    python -m stremio.subserver --uninstall                  do not start at login any more

At login it is started by the Run key on Windows and by a systemd user service on Linux.

Put the address it prints (http://192.168.x.x:7001) in the add-on's settings, field "Субтитри от
компютъра". The add-on then offers "От компютъра" for every film and episode; when it is chosen the
TV asks this server, which picks the best file of the folder for the video: by IMDb id, title, year,
season/episode and closeness to the video's file name. A Bulgarian file, recognised by its text, goes
before one in another language. Sub-folders are searched too.

TV playlists: the .m3u / .m3u8 files in the sub-folder M3U are served as one list at /m3u. That address
(http://192.168.x.x:7001/m3u) goes into the Kodi add-on's settings, Телевизия -> Мой списък с канали.
Stremio cannot use it: there the list is read by the add-on on Vercel, which does not reach this computer.

Nothing leaves the home network: the add-on on Vercel only writes this address into the list.
"""
import json as _json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from functools import lru_cache
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, quote
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugin.video.streamer"))
from resources.lib import tv  # noqa: E402
from resources.lib.subtitles.release import YEAR, norm_title, season_episode, tokens  # noqa: E402
from resources.lib.subtitles.textsub import decode, to_kodi  # noqa: E402

DEFAULT_FOLDER = r"F:\Subtitles" if os.name == "nt" else os.path.expanduser("~/Subtitles")
DEFAULT_PORT = 7001
SUB_EXT = (".srt", ".sub", ".ass", ".ssa", ".vtt", ".smi")
TYPES = {"srt": "application/x-subrip", "vtt": "text/vtt", "ass": "text/x-ssa", "ssa": "text/x-ssa",
         "smi": "application/smil"}
NOISE = {"bg", "bul", "bulgarian", "sub", "subs", "x264", "x265", "h264", "h265", "hevc", "web", "dl",
         "webrip", "bluray", "brrip", "bdrip", "dvdrip", "hdtv", "720p", "1080p", "2160p", "aac", "ac3"}
SCAN_TTL = 30
M3U_FOLDER = "M3U"
M3U_OPTIONS = {"User-Agent": "http-user-agent", "Referer": "http-referrer", "Origin": "http-origin"}

_scan = {"at": 0, "files": []}
_scan_lock = threading.Lock()


def files(folder):
    """[(relative path, tokens of the path)] of every subtitle file, re-read at most every 30 s."""
    with _scan_lock:
        if time.time() - _scan["at"] > SCAN_TTL:
            found = []
            for dirpath, _, names in os.walk(folder):
                for name in names:
                    if name.lower().endswith(SUB_EXT):
                        rel = os.path.relpath(os.path.join(dirpath, name), folder)
                        found.append((rel, set(tokens(os.path.splitext(rel)[0]))))
            _scan.update(at=time.time(), files=found)
        return _scan["files"]


def playlists(folder):
    """[(file name without extension, its channels)] of the M3U sub-folder, read anew every time."""
    base = os.path.join(folder, M3U_FOLDER)
    out = []
    for name in sorted(os.listdir(base), key=str.lower) if os.path.isdir(base) else []:
        stem, ext = os.path.splitext(name)
        if ext.lower() not in (".m3u", ".m3u8"):
            continue
        try:
            with open(os.path.join(base, name), "rb") as fh:
                data = fh.read()
        except OSError as e:  # e.g. still being copied
            sys.stderr.write("m3u %s: %s\n" % (name, e))
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1251", "replace")
        out.append((stem, tv.parse_m3u(text)))
    return out


def merged_m3u(lists):
    """One playlist of them all; with several files the file name leads the group of each channel."""
    lines = ["#EXTM3U"]
    for stem, channels in lists:
        for c in channels:
            group = c["group"]
            if len(lists) > 1:
                group = stem if group == tv.NO_GROUP else "%s: %s" % (stem, group)
            lines.append('#EXTINF:-1 tvg-logo="%s" group-title="%s",%s'
                         % (c["logo"], re.sub(r'[";]', " ", group), c["name"]))
            lines += ["#EXTVLCOPT:%s=%s" % (M3U_OPTIONS[k], v) for k, v in c["headers"].items()]
            lines.append(c["url"])
    return "\n".join(lines) + "\n"


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def score(rel, toks, want):
    """Points of one file for the video, or None if it cannot be its subtitle."""
    name = os.path.basename(rel)
    s, e = season_episode(name)
    if e is None:  # 'Show/Season 2/05.srt', or the season only in the folder name
        s2, e2 = season_episode(rel)
        s, e = (s if s is not None else s2), e2
    if e is None and want["episode"] is not None:
        m = re.match(r"^(\d{1,3})\b", name)
        e = int(m.group(1)) if m else None
    if want["episode"] is not None:
        if e != want["episode"] or (s is not None and s != want["season"]):
            return None
    elif e is not None and s is not None:
        return None  # an episode, the video is a film

    points = 0
    if want["imdb"] and want["imdb"] in toks:
        points += 100
    elif want["titles"]:
        best = 0
        for title in want["titles"]:
            words = tokens(norm_title(title))
            if words and all(w in toks for w in words):
                best = max(best, 20 + len(words))
        if not best:
            return None
        points += best
    years = {int(y) for y in YEAR.findall(os.path.splitext(rel)[0])}
    if want["year"] and years and want["episode"] is None:  # a series gives its first year
        points += 5 if want["year"] in years else -10
    stem = want["stem"]
    if stem:
        if os.path.splitext(name)[0].lower().startswith(stem.lower()):
            points += 50
        points += len((set(tokens(stem)) - NOISE) & toks)
    if not want["titles"] and not want["imdb"] and points < 3:
        return None  # only the file name was known and too little of it matches
    return points


@lru_cache(maxsize=1024)
def _bulgarian(path, mtime, size):
    with open(path, "rb") as fh:
        text = decode(fh.read()).lower()
    cyrillic = len(re.findall("[а-я]", text))
    other = len(re.findall("[ыэёіїєјљњћђў]", text))  # Russian, Ukrainian, Belarusian, Serbian, Macedonian
    return cyrillic > len(re.findall("[a-z]", text)) and other * 200 < cyrillic


def is_bulgarian(path):
    """By the text: the file names often do not say the language, or say it wrong."""
    try:
        st = os.stat(path)
        return _bulgarian(path, st.st_mtime_ns, st.st_size)
    except OSError:  # e.g. deleted since the scan
        return False


def rank(folder, rel, points, want):
    """Sort key of a file that fits: Bulgarian first, then the points.

    When it is not certain that the file is for this video (no title known, or a film of another
    year) the points go first and the language only decides between equal ones.
    """
    bulgarian = is_bulgarian(os.path.join(folder, rel))
    sure = bool(want["titles"] or want["imdb"])
    if want["year"] and want["episode"] is None:
        years = {int(y) for y in YEAR.findall(os.path.splitext(rel)[0])}
        sure = sure and (not years or want["year"] in years)
    return bulgarian and sure, points, bulgarian, rel


def best_file(folder, want):
    scored = [(score(rel, toks, want), rel) for rel, toks in files(folder)]
    ranked = [rank(folder, rel, points, want) for points, rel in scored if points is not None]
    return max(ranked)[-1] if ranked else None


try:
    from maimuna_browser import get_session as _maimuna_session
except ImportError:
    _maimuna_session = None


def _maimuna(path, q, start_response, cors):
    if _maimuna_session is None:
        start_response("503 Service Unavailable", cors + [("Content-Type", "text/plain")])
        return [b"playwright is not installed on this server"]
    base_url = q.get("url", "https://maimuna.ru").rstrip("/")
    username = q.get("user", "")
    password = q.get("pass", "")
    try:
        session = _maimuna_session(base_url, username, password)
    except RuntimeError as e:
        start_response("503 Service Unavailable", cors + [("Content-Type", "text/plain")])
        return [str(e).encode()]
    action = path[len("/maimuna"):]      # /page, /magnet
    if action == "/page":
        page_path = q.get("path", "/")
        params = {k: v for k, v in q.items()
                  if k not in ("user", "pass", "url", "path")}
        try:
            html = session.get_page(page_path, params or None)
        except Exception as e:
            sys.stderr.write("maimuna page %s: %s\n" % (page_path, e))
            start_response("502 Bad Gateway", cors + [("Content-Type", "text/plain")])
            return [str(e).encode()]
        start_response("200 OK", cors + [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Cache-Control", "no-cache")])
        return [html.encode("utf-8")]
    if action == "/magnet":
        torrent_id = q.get("id", "")
        if not torrent_id:
            start_response("400 Bad Request", cors + [("Content-Type", "text/plain")])
            return [b"missing id parameter"]
        try:
            session.get_page("/torrent/%s" % torrent_id)
            magnet = session.get_magnet(torrent_id)
        except Exception as e:
            sys.stderr.write("maimuna magnet %s: %s\n" % (torrent_id, e))
            start_response("502 Bad Gateway", cors + [("Content-Type", "text/plain")])
            return [str(e).encode()]
        if magnet:
            start_response("200 OK", cors + [
                ("Content-Type", "application/json"),
                ("Cache-Control", "no-cache")])
            return [_json.dumps({"magnet": magnet}).encode()]
        start_response("404 Not Found", cors + [("Content-Type", "text/plain")])
        return [b"magnet not found"]
    start_response("404 Not Found", cors + [("Content-Type", "text/plain")])
    return [b"unknown maimuna endpoint"]


def make_app(folder):
    def app(environ, start_response):
        path = environ.get("PATH_INFO") or "/"
        q = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING") or "").items()}
        cors = [("Access-Control-Allow-Origin", "*")]
        if path.startswith("/maimuna/"):
            return _maimuna(path, q, start_response, cors)
        if path.startswith("/match"):
            want = {
                "imdb": (q.get("imdb") or "").lower(),
                "titles": [t for t in (q.get("t") or "").split("|") if t],
                "year": _int(q.get("y")),
                "season": _int(q.get("s")),
                "episode": _int(q.get("e")),
                "stem": q.get("f") or "",
            }
            if want["season"] is None and want["episode"] is not None:
                want["season"] = 1
            rel = best_file(folder, want)
            sys.stderr.write("match %s -> %s\n" % ({k: v for k, v in want.items() if v}, rel))
            got = None
            if rel:
                with open(os.path.join(folder, rel), "rb") as fh:
                    got = to_kodi(rel, fh.read(), None)
            if not got:
                start_response("404 Not Found", cors + [("Content-Type", "text/plain")])
                return [b"no subtitle for this video"]
            ext, text = got
            start_response("200 OK", cors + [
                ("Content-Type", "%s; charset=utf-8" % TYPES.get(ext, "text/plain")),
                ("Content-Disposition", 'inline; filename="subtitle.%s"' % ext),
                ("Cache-Control", "no-cache")])
            return [text.encode("utf-8")]
        if re.match(r"(?i)/m3u(/|$)", path):
            # /m3u: all the files; /m3u/<file name>: one of them
            wanted = os.path.splitext(path.encode("latin-1").decode("utf-8", "replace")[5:])[0].lower()
            lists = [x for x in playlists(folder) if not wanted or x[0].lower() == wanted]
            sys.stderr.write("m3u: %s\n" % ", ".join("%s (%d)" % (n, len(c)) for n, c in lists))
            start_response("200 OK", cors + [("Content-Type", "audio/x-mpegurl; charset=utf-8"),
                                             ("Cache-Control", "no-cache")])
            return [merged_m3u(lists).encode("utf-8")]
        if path == "/":
            count = len(files(folder))
            lists = playlists(folder)
            maimuna_ok = "да" if _maimuna_session else "не (няма playwright)"
            body = ("<!DOCTYPE html><meta charset=utf-8><title>Streamer subserver</title>"
                    "<p>Streamer: %d файла със субтитри в %s</p>"
                    "<p>M3U списъци: %d, канали: %d (<a href=/m3u>/m3u</a>)</p>"
                    "<p>Маймуна Торент: %s</p>"
                    % (count, folder, len(lists), sum(len(c) for _, c in lists),
                       maimuna_ok)).encode("utf-8")
            start_response("200 OK", cors + [("Content-Type", "text/html; charset=utf-8")])
            return [body]
        start_response("404 Not Found", cors + [("Content-Type", "text/plain")])
        return [b"not found"]
    return app


class ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    # on Windows SO_REUSEADDR would let a second server take the same port without an error
    allow_reuse_address = os.name != "nt"


class Handler(WSGIRequestHandler):
    def log_message(self, fmt, *args):
        pass  # matches are logged by the app


def lan_ip():
    """This computer's address in the home network. The UDP 'connect' sends nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Streamer subserver"
LOG_FILE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Streamer", "subserver.log")


def _python(name):
    return os.path.join(os.path.dirname(sys.executable), name)


def start_hidden(folder, port):
    """Start the server without a window; its output goes to LOG_FILE, written anew at each start.

    python.exe rather than pythonw.exe: Windows Firewall allows programs by their path, and
    python.exe is the one the user allowed when starting the server by hand.
    """
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    with open(LOG_FILE, "w", encoding="utf-8") as log:
        return subprocess.Popen([_python("python.exe"), "-u", os.path.abspath(__file__), folder, str(port)],
                                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env=dict(os.environ, PYTHONUTF8="1"), creationflags=subprocess.CREATE_NO_WINDOW)


def port_taken(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


UNIT = "streamer-subserver.service"
UNIT_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                         "systemd", "user", UNIT)
# Restart: the folder may be on a disk that is not mounted yet
UNIT_TEXT = """[Unit]
Description=Streamer subserver (subtitles and M3U lists for the TV)
StartLimitIntervalSec=0

[Service]
ExecStart=%s
Environment=PYTHONUNBUFFERED=1 PYTHONUTF8=1
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
"""


def _unit_arg(arg):
    """One argument of ExecStart: quoted, with systemd's own special characters escaped."""
    for char, escaped in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%"), ("$", "$$")):
        arg = arg.replace(char, escaped)
    return '"%s"' % arg


def _systemctl(*args):
    try:
        done = subprocess.run(("systemctl", "--user") + args, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
    except FileNotFoundError:
        sys.exit("Автоматичното пускане иска systemd, а systemctl го няма.")
    if done.returncode:
        sys.exit("systemctl --user %s: %s" % (" ".join(args), done.stdout.strip()))


def install_systemd(folder, port):
    command = [sys.executable, os.path.abspath(__file__), folder, str(port)]
    if os.path.exists(UNIT_FILE):
        _systemctl("stop", UNIT)  # so that its own port is not reported as taken
    os.makedirs(os.path.dirname(UNIT_FILE), exist_ok=True)
    with open(UNIT_FILE, "w", encoding="utf-8") as fh:
        fh.write(UNIT_TEXT % " ".join(_unit_arg(a) for a in command))
    _systemctl("daemon-reload")
    _systemctl("enable", UNIT)
    print("Сървърът ще се пуска при влизане в системата: %s, порт %d" % (folder, port))
    print("Дневник: journalctl --user -u %s" % UNIT)
    if port_taken(port):
        print("Порт %d вече е зает (сървърът сигурно работи), затова сега не пускам втори." % port)
    else:
        _systemctl("start", UNIT)
        print("Пуснат е и сега: http://%s:%d" % (lan_ip(), port))


def uninstall_systemd():
    if not os.path.exists(UNIT_FILE):
        print("Сървърът не е бил настроен да се пуска автоматично.")
        return
    _systemctl("disable", "--now", UNIT)
    os.remove(UNIT_FILE)
    _systemctl("daemon-reload")
    print("Сървърът е спрян и вече няма да се пуска автоматично.")


def install(folder, port):
    if os.name != "nt":
        return install_systemd(folder, port)
    import winreg
    command = subprocess.list2cmdline([_python("pythonw.exe"), os.path.abspath(__file__), "--hidden",
                                       folder, str(port)])
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
    print("Сървърът ще се пуска при влизане в Windows: %s, порт %d" % (folder, port))
    print("Дневник: %s" % LOG_FILE)
    if port_taken(port):
        print("Порт %d вече е зает (сървърът сигурно работи), затова сега не пускам втори." % port)
    else:
        start_hidden(folder, port)
        print("Пуснат е и сега: http://%s:%d" % (lan_ip(), port))


def uninstall():
    if os.name != "nt":
        return uninstall_systemd()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
        print("Сървърът вече няма да се пуска с Windows. Ако работи сега, остава пуснат.")
    except FileNotFoundError:
        print("Сървърът не е бил настроен да се пуска с Windows.")


def main():
    args = sys.argv[1:]
    mode = args.pop(0) if args and args[0].startswith("--") else ""
    if mode not in ("", "--install", "--uninstall", "--hidden"):
        sys.exit("Непозната настройка %s" % mode)
    if mode == "--hidden" and os.name != "nt":
        sys.exit("%s работи само под Windows" % mode)
    if mode == "--uninstall":
        return uninstall()
    port = DEFAULT_PORT
    if args and args[-1].isdigit():
        port = int(args.pop())
    folder = os.path.abspath(args[0] if args else DEFAULT_FOLDER)
    if not os.path.isdir(folder):
        sys.exit("Няма папка %s" % folder)
    if mode == "--install":
        return install(folder, port)
    if mode == "--hidden":
        start_hidden(folder, port)
        return
    os.makedirs(os.path.join(folder, M3U_FOLDER), exist_ok=True)
    try:
        httpd = make_server("0.0.0.0", port, make_app(folder), server_class=ThreadingServer, handler_class=Handler)
    except OSError as e:
        sys.exit("Порт %d е зает, сървърът сигурно вече работи (%s)" % (port, e))
    print("Субтитри от %s (%d файла)" % (folder, len(files(folder))))
    print("Адрес за настройките на добавката: http://%s:%d" % (lan_ip(), port))
    lists = playlists(folder)
    print("M3U списъци от %s: %d (%d канала)" % (os.path.join(folder, M3U_FOLDER), len(lists),
                                               sum(len(c) for _, c in lists)))
    print("Адрес за Kodi (Настройки -> Телевизия -> Мой списък): http://%s:%d/m3u" % (lan_ip(), port))
    print("Спиране: Ctrl+C", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
