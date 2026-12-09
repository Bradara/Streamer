# -*- coding: utf-8 -*-
"""Subtitle text: encoding detection, MicroDVD -> SRT. Pure Python."""
import re

MICRODVD = re.compile(r"^\{(\d+)\}\{(\d*)\}(.*)$")
SRT_TIME = re.compile(r"\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->")


def decode(data):
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        # Bulgarian subtitles are almost always Windows-1251 otherwise
        return data.decode("cp1251", "replace")


def _ts(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def microdvd_to_srt(text, fps):
    """'{100}{200}Line one|Line two' -> SRT. Frame numbers are converted with `fps`."""
    out = []
    n = 0
    for line in text.splitlines():
        m = MICRODVD.match(line.strip())
        if not m:
            continue
        start = int(m.group(1))
        if start == 1 and m.group(2) == "1":
            # '{1}{1}23.976' header gives the fps the file was made for
            header = re.match(r"^\d+(?:[.,]\d+)?$", m.group(3).strip())
            if header:
                fps = float(m.group(3).strip().replace(",", ".")) or fps
                continue
        end = int(m.group(2)) if m.group(2) else start + int(fps * 3)
        body = re.sub(r"\{[^}]*\}", "", m.group(3))  # style codes like {y:i}
        body = "\n".join(part.lstrip("/") for part in body.split("|")).strip()
        if not body:
            continue
        n += 1
        out.append("%d\n%s --> %s\n%s\n" % (n, _ts(start / fps), _ts(end / fps), body))
    return "\n".join(out)


def to_kodi(name, data, fps):
    """(extension, unicode text) ready to save, or None if the format is not understood."""
    text = decode(data).replace("\r\n", "\n").replace("\r", "\n")
    ext = name.rsplit(".", 1)[-1].lower()
    if ext in ("ass", "ssa", "smi", "vtt"):
        return ext, text
    if SRT_TIME.search(text):
        return "srt", text  # also .sub files that are really SRT
    if MICRODVD.match(text.lstrip().split("\n", 1)[0].strip()):
        srt = microdvd_to_srt(text, fps or 23.976)
        return ("srt", srt) if srt else None
    return None
