# -*- coding: utf-8 -*-
"""BGMTTS: the Bulgarian voice of bgmtts (monydochev, MIT), synthesized on a computer in the home network.

The ONNX models cannot run inside Kodi's Python (no onnxruntime there, least of all on a TV), so the voice runs on a
Windows computer that has the BGMTTS voice installed, through tools/bgmtts_server.py of this repository:

    POST <server>/speak  {"text", "voice", "speed"}  ->  audio/wav (24 kHz mono)
    GET  <server>/ping
"""
import json
import urllib.request

from .. import net

DEFAULT_SERVER = "http://192.168.0.85:5180"
# setting index -> (voice id of bgmtts, name)
VOICES = (("woman", "Симона"), ("woman2", "Симона 2"), ("woman3", "Симона 3"), ("man", "Симеон"), ("man2", "Симеон 2"))
TIMEOUT = 120  # a long page on a slow computer


def server_url(setting):
    url = (setting or DEFAULT_SERVER).strip().rstrip("/")
    if not url.startswith("http"):
        url = "http://" + url
    if url.count(":") < 2:  # no port given
        url += ":5180"
    return url


def synthesize(text, server, voice="woman", rate=0):
    """Text -> WAV bytes. rate is the Edge-style percentage (-50..50), turned into a speed factor."""
    body = json.dumps({"text": text, "voice": voice, "speed": 1.0 + rate / 100.0}).encode("utf-8")
    req = urllib.request.Request(server_url(server) + "/speak", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": net.USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def ping(server):
    with urllib.request.urlopen(server_url(server) + "/ping", timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))
