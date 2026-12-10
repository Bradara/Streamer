# -*- coding: utf-8 -*-
"""BGMTTS over HTTP for Streamer: the Bulgarian voice of this computer, for Kodi on the TV.

Uses the BGMTTS Windows voice that is already installed (its embedded Python, models and bgmtts_host.py):

    "C:\\Program Files\\BGMTTS2\\host\\python\\pythonw.exe" bgmtts_server.py [--port 5180] [--install DIR]

    GET  /ping                        {"ok": true, "voices": [...], "version": ...}
    POST /speak  JSON {"text": ..., "voice": "woman", "speed": 1.0}
                 -> audio/wav, 16-bit PCM, 24 kHz mono

Only clients from the local network (private addresses) are answered. One reading at a time; the models stay
loaded, so a page of a book (~2000 characters) takes a few seconds.
The voice and its models are bgmtts by monydochev (MIT); see bgmtts-tools for the Windows voice.
"""
import argparse
import io
import ipaddress
import json
import logging
import os
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_INSTALL = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BGMTTS2"
DEFAULT_PORT = 5180
MAX_TEXT = 20000  # characters in one request (a book page is ~2000)
VOICES = ("woman", "woman2", "woman3", "man", "man2")
RATE = 24000

log = logging.getLogger("bgmtts-server")
SYNTH = None
HOST = None  # the bgmtts_host module of the installed voice
LOCK = threading.Lock()  # one synthesis at a time: the sessions are shared


def load(install):
    global SYNTH, HOST
    host_dir = install / "host"
    sys.path.insert(0, str(host_dir))
    import bgmtts_host
    HOST = bgmtts_host
    SYNTH = bgmtts_host.Synth(host_dir / "models", 0)
    log.info("models loaded in %.1f s from %s (bgmtts host %s)", SYNTH.load_seconds, host_dir,
             getattr(bgmtts_host, "VERSION", "?"))


def speak(text, voice, speed):
    """Text -> WAV bytes (every sentence of it, with the host's pauses)."""
    pcm = []
    with LOCK:
        SYNTH.sync_stress()
        for vi, sentence in SYNTH.sentences(text, voice, False):
            try:
                pcm.append(SYNTH.pcm(sentence, vi, speed))
            except Exception as e:  # a bad sentence must not stop the page
                log.warning("synth failed (%s): %r", e, sentence[:80])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(pcm))
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = "bgmtts-streamer/1.0"

    def _allowed(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            return True
        self.send_error(403, "local network only")
        return False

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] == "/ping":
            self._json(200, {"ok": True, "voices": list(VOICES), "version": getattr(HOST, "VERSION", "?"),
                             "stress": SYNTH.stress_name})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] != "/speak":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(min(length, MAX_TEXT * 4 + 1024)).decode("utf-8"))
            text = str(req.get("text", ""))[:MAX_TEXT]
            voice = str(req.get("voice", "woman"))
            voice = voice if voice in VOICES else "woman"
            speed = min(3.0, max(0.3, float(req.get("speed", 1.0))))
        except (ValueError, TypeError) as e:
            self._json(400, {"error": str(e)})
            return
        t0 = time.perf_counter()
        try:
            audio = speak(text, voice, speed)
        except Exception as e:
            log.exception("speak failed")
            self._json(500, {"error": str(e)})
            return
        log.info("%s: %d chars, %s x%.2f -> %.1f s of audio in %.1f s", self.client_address[0], len(text), voice,
                 speed, (len(audio) - 44) / 2.0 / RATE, time.perf_counter() - t0)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.client_address[0], fmt % args)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--install", type=Path, default=DEFAULT_INSTALL, help="folder of the installed BGMTTS voice")
    ap.add_argument("--log", type=Path,
                    default=Path(os.environ.get("LOCALAPPDATA", ".")) / "BGMTTS" / "streamer-server.log")
    args = ap.parse_args(argv)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(args.log, encoding="utf-8")]
    if sys.stderr is not None:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    load(args.install)
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    log.info("listening on %s:%d", args.bind, args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
