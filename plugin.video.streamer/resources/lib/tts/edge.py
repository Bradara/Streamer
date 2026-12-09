# -*- coding: utf-8 -*-
"""Text to speech with Microsoft Edge's online "Read Aloud" voices.

Unofficial service (the same one the edge-tts project uses); protocol details follow
edge-tts. Pure Python: a minimal WebSocket client over ssl, no external modules.

    mp3_bytes = synthesize("Здравей, свят!", "bg-BG-KalinaNeural", rate=0)
"""
import base64
import calendar
import email.utils
import os
import re
import socket
import ssl
import struct
import time
import uuid
from xml.sax.saxutils import escape

from .edge_drm import TRUSTED_CLIENT_TOKEN, generate_sec_ms_gec_v2

HOST = "speech.platform.bing.com"
PATH = "/consumer/speech/synthesize/readaloud/edge/v1"
CHROMIUM_FULL_VERSION = "143.0.3650.75"
CHROMIUM_MAJOR = CHROMIUM_FULL_VERSION.split(".")[0]
SEC_MS_GEC_VERSION = "2-" + CHROMIUM_FULL_VERSION
HEADERS = [
    ("Pragma", "no-cache"),
    ("Cache-Control", "no-cache"),
    ("Origin", "chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold"),
    ("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/%s.0.0.0 Safari/537.36 Edg/%s.0.0.0" % (CHROMIUM_MAJOR, CHROMIUM_MAJOR)),
    ("Accept-Encoding", "gzip, deflate, br, zstd"),
    ("Accept-Language", "en-US,en;q=0.9"),
]
MAX_CHUNK_BYTES = 3000      # edge-tts uses 4096 bytes of escaped text per request
TIMEOUT = 30

VOICES = {  # language -> (female, male)
    "bg": ("bg-BG-KalinaNeural", "bg-BG-BorislavNeural"),
    "ru": ("ru-RU-SvetlanaNeural", "ru-RU-DmitryNeural"),
    "en": ("en-US-AriaNeural", "en-US-GuyNeural"),
}

_clock_skew = 0.0


class TTSError(Exception):
    pass


def detect_language(text):
    """'bg', 'ru' or 'en' from a text sample."""
    sample = text[:20000].lower()
    cyr = len(re.findall(r"[а-яё]", sample))
    lat = len(re.findall(r"[a-z]", sample))
    if cyr < lat:
        return "en"
    ru_marks = sum(sample.count(c) for c in "ыэё")
    bg_marks = len(re.findall(r"ъ(?![аеёиоуыэюя\s])|ъ[а-я]", sample)) + sample.count(" ще ")
    return "ru" if ru_marks > bg_marks else "bg"


def voice_long_name(short):
    m = re.match(r"^([a-z]{2,})-([A-Z]{2,})-(.+Neural)$", short)
    if not m:
        return short
    return "Microsoft Server Speech Text to Speech Voice (%s-%s, %s)" % m.groups()


def split_text(text, limit=MAX_CHUNK_BYTES):
    """Split into chunks of at most `limit` UTF-8 bytes at sentence / word boundaries."""
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?…;:\n])\s+", text):
        candidate = (current + " " + sentence).strip() if current else sentence
        if len(candidate.encode("utf-8")) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
        current = ""
        while len(sentence.encode("utf-8")) > limit:  # very long sentence: cut at a space
            cut = sentence[:limit // 2]
            idx = cut.rfind(" ")
            idx = idx if idx > 0 else len(cut)
            chunks.append(sentence[:idx])
            sentence = sentence[idx:].strip()
        current = sentence
    if current.strip():
        chunks.append(current)
    return chunks


def synthesize(text, voice, rate=0):
    """Return MP3 bytes (24 kHz mono) for text. rate is a percentage, e.g. -10 or 20."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", text)
    audio = b""
    for chunk in split_text(text):
        if chunk.strip():
            audio += _with_fallback(chunk, voice, rate)
    return audio


# Voices the service sometimes refuses (connection reset), with a stand-in of the same gender.
# Multilingual voices read Russian/Bulgarian text in the text's language.
FALLBACK = {
    "ru-RU-DmitryNeural": "en-US-AndrewMultilingualNeural",
    "bg-BG-BorislavNeural": "en-US-AndrewMultilingualNeural",
    "ru-RU-SvetlanaNeural": "en-US-EmmaMultilingualNeural",
    "bg-BG-KalinaNeural": "en-US-EmmaMultilingualNeural",
}
_broken = set()


def _with_fallback(chunk, voice, rate):
    if voice in _broken and voice in FALLBACK:
        voice = FALLBACK[voice]
    try:
        return _with_retries(chunk, voice, rate)
    except (OSError, TTSError):
        if voice not in FALLBACK:
            raise
        _broken.add(voice)
        return _with_retries(chunk, FALLBACK[voice], rate)


def _with_retries(chunk, voice, rate, attempts=3):
    """The service occasionally resets connections; retry those a couple of times."""
    for attempt in range(attempts):
        try:
            return _synthesize_chunk(chunk, voice, rate)
        except (OSError, TTSError):
            if attempt == attempts - 1:
                raise
            time.sleep(1 + attempt)


# ---------------------------------------------------------------- protocol

def _date_string():
    return time.strftime("%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)", time.gmtime())


def _synthesize_chunk(text, voice, rate, retried=False):
    global _clock_skew
    query = "TrustedClientToken=%s&ConnectionId=%s&Sec-MS-GEC=%s&Sec-MS-GEC-Version=%s" % (
        TRUSTED_CLIENT_TOKEN, uuid.uuid4().hex,
        generate_sec_ms_gec_v2(time.time() + _clock_skew), SEC_MS_GEC_VERSION)
    try:
        ws = _WebSocket(HOST, PATH + "?" + query)
    except _HandshakeError as e:
        # 403 usually means our clock is off: adopt the server's time once and retry
        if e.status == 403 and not retried and e.date:
            _clock_skew += e.date - time.time()
            return _synthesize_chunk(text, voice, rate, True)
        raise TTSError("Edge TTS отказа връзка (HTTP %s)" % e.status)
    try:
        ws.send_text(
            "X-Timestamp:%s\r\nContent-Type:application/json; charset=utf-8\r\nPath:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{'
            '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"},'
            '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n' % _date_string())
        ssml = ("<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
                "<voice name='%s'><prosody pitch='+0Hz' rate='%+d%%' volume='+0%%'>%s</prosody></voice></speak>"
                % (voice_long_name(voice), int(rate), escape(text)))
        ws.send_text("X-RequestId:%s\r\nContent-Type:application/ssml+xml\r\nX-Timestamp:%sZ\r\nPath:ssml\r\n\r\n%s"
                     % (uuid.uuid4().hex, _date_string(), ssml))
        audio = []
        while True:
            opcode, payload = ws.recv()
            if opcode == 1:  # text: look for end of turn
                header = payload.split(b"\r\n\r\n", 1)[0]
                if b"Path:turn.end" in header:
                    break
            elif opcode == 2 and len(payload) >= 2:
                hlen = struct.unpack(">H", payload[:2])[0]
                headers = payload[2:2 + hlen]
                if b"Path:audio" in headers:
                    audio.append(payload[2 + hlen:])
            elif opcode == 8:
                raise TTSError("Edge TTS затвори връзката")
        if not audio:
            raise TTSError("Edge TTS не върна аудио")
        return b"".join(audio)
    finally:
        ws.close()


class _HandshakeError(Exception):
    def __init__(self, status, date=None):
        Exception.__init__(self, status)
        self.status = status
        self.date = date


class _WebSocket(object):
    """Just enough of RFC 6455 for one request/response exchange (no extensions)."""

    def __init__(self, host, path):
        raw = socket.create_connection((host, 443), timeout=TIMEOUT)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        lines = ["GET %s HTTP/1.1" % path, "Host: %s" % host, "Upgrade: websocket",
                 "Connection: Upgrade", "Sec-WebSocket-Key: %s" % key, "Sec-WebSocket-Version: 13",
                 "Cookie: muid=%s;" % os.urandom(16).hex().upper()]
        lines += ["%s: %s" % h for h in HEADERS]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))
        head = self._read_until(b"\r\n\r\n").decode("latin-1")
        status = int(head.split(" ", 2)[1])
        if status != 101:
            date = None
            m = re.search(r"^date:\s*(.+)$", head, re.I | re.M)
            if m:
                parsed = email.utils.parsedate(m.group(1).strip())
                date = calendar.timegm(parsed) if parsed else None
            self.close()
            raise _HandshakeError(status, date)

    def _read_until(self, marker):
        while marker not in self.buf:
            data = self.sock.recv(65536)
            if not data:
                raise TTSError("връзката прекъсна")
            self.buf += data
        head, self.buf = self.buf.split(marker, 1)
        return head

    def _read_exact(self, n):
        while len(self.buf) < n:
            data = self.sock.recv(max(65536, n - len(self.buf)))
            if not data:
                raise TTSError("връзката прекъсна")
            self.buf += data
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send_text(self, text):
        self._send_frame(1, text.encode("utf-8"))

    def recv(self):
        """Return (opcode, payload) of the next complete message; answers pings."""
        message, msg_opcode = b"", None
        while True:
            b1, b2 = self._read_exact(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if b2 & 0x80 else None
            payload = self._read_exact(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 9:          # ping
                self._send_frame(10, payload)
                continue
            if opcode == 10:         # pong
                continue
            if opcode == 8:
                return 8, payload
            if opcode != 0:
                msg_opcode = opcode
            message += payload
            if fin:
                return msg_opcode, message

    def close(self):
        try:
            self._send_frame(8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass
