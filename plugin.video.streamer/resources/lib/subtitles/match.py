# -*- coding: utf-8 -*-
"""Scoring of subtitle candidates against the video being played. Pure Python."""
import math
import re

from .release import norm_title, resolution, season_episode, source_family, tokens

# words that say nothing about which release the subtitles were timed for
NOISE = {"x264", "x265", "h264", "h265", "hevc", "avc", "aac", "ac3", "dts", "dd5", "ddp5", "5", "1", "2", "0",
         "mkv", "mp4", "avi", "srt", "sub", "the", "a", "and", "of", "bg", "bul", "proper", "repack"}
GROUP_POINTS = 40


def _title_ok(cand, ctx):
    base = norm_title(re.split(r"\s+-\s+(?:\d|season)", cand["title"], flags=re.I)[0])
    return any(norm_title(t) == base for t in ctx["titles"])


def score(cand, ctx, video_fps=None, file_names=()):
    """Points for a candidate, or None when it is for another movie/episode.

    file_names: names inside the archive, when already known (they often carry the release name).
    Returns (points, reasons, exact): reasons is a short list of what matched, for the UI;
    exact means the subtitles name the same release group, i.e. they were timed for this very file.
    """
    # same title
    if ctx["imdb"] and cand.get("imdb"):
        if cand["imdb"] != ctx["imdb"]:
            return None
    elif not _title_ok(cand, ctx):
        return None
    if ctx["season"] is None:
        if cand["season"] is not None:
            return None
        if ctx["year"] and cand["year"] and abs(cand["year"] - ctx["year"]) > 1 and not ctx["imdb"]:
            return None
    else:
        if cand["season"] != ctx["season"]:
            return None
        if cand["episode"] is not None and ctx["episode"] is not None and cand["episode"] != ctx["episode"]:
            return None
    if cand.get("cds", 1) > 1:
        return None  # the video is one file; split subtitles would need merging

    points, reasons = 0.0, []
    text = " ".join([cand.get("info", "")] + list(file_names))
    words = set(tokens(text)) - NOISE

    if cand.get("hash_match"):
        # OpenSubtitles knows these were made for this very file
        points += 100
        reasons.append("хеш")
    exact = bool(cand.get("hash_match") or (ctx["group"] and ctx["group"] in words))
    if ctx["group"] and ctx["group"] in words:
        points += GROUP_POINTS
        reasons.append(ctx["group"].upper())

    want = set(tokens(ctx["stem"])) - NOISE - set(tokens(" ".join(ctx["titles"])))
    if want:
        overlap = len(want & words) / float(len(want))
        points += 20 * overlap

    cand_source = source_family(text)
    if ctx["source"] and cand_source:
        if cand_source == ctx["source"]:
            points += 20
            reasons.append(cand_source)
        else:
            points -= 10

    if ctx["resolution"] and resolution(text) == ctx["resolution"]:
        points += 5

    fps = cand.get("fps")
    if video_fps and fps:
        if abs(fps - video_fps) < 0.05:
            points += 15
            reasons.append("%g fps" % fps)
        elif abs(fps * 1000 / 1001 - video_fps) < 0.05 or abs(fps - video_fps * 1000 / 1001) < 0.05:
            points += 5  # 24 vs 23.976 drift only slowly
        else:
            points -= 25  # 25 vs 23.976: the timing slides away within minutes

    if ctx["season"] is not None:
        if cand["episode"] is not None:
            points += 5
        if file_names and ctx["episode"] is not None and not pick_file(file_names, ctx):
            return None

    if cand.get("machine"):
        points -= 30  # machine translations into Bulgarian are poor
        reasons.append("машинен превод")
    points += min(5.0, math.log10(cand.get("downloads", 0) + 1))
    if cand.get("fmt") == "srt":
        points += 2
    return points, reasons, exact


def pick_file(names, ctx):
    """The subtitle file inside an archive that belongs to the video, or None."""
    names = [n for n in names if not re.search(r"\bcd\s*[2-9]\b", n, re.I)]
    if ctx["season"] is not None and ctx["episode"] is not None:
        matching = []
        for n in names:
            s, e = season_episode(n)
            if e is None:
                m = re.match(r"^(\d{1,3})\b", n)
                e = int(m.group(1)) if m else None
            if e == ctx["episode"] and (s is None or s == ctx["season"]):
                matching.append(n)
        names = matching
    if not names:
        return None
    if len(names) == 1:
        return names[0]
    # several versions in one archive: the one closest to the release name
    want = set(tokens(ctx["stem"])) - NOISE

    def closeness(n):
        return (len(want & set(tokens(n))), n.lower().endswith(".srt"))
    return max(names, key=closeness)
