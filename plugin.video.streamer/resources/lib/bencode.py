# -*- coding: utf-8 -*-
"""Minimal bencode decoder, enough to read the file list of a .torrent."""


def decode(data):
    value, _ = _decode(data, 0)
    return value


def _decode(data, i):
    c = data[i:i + 1]
    if c == b"i":
        end = data.index(b"e", i)
        return int(data[i + 1:end]), end + 1
    if c == b"l":
        i += 1
        out = []
        while data[i:i + 1] != b"e":
            v, i = _decode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"d":
        i += 1
        out = {}
        while data[i:i + 1] != b"e":
            k, i = _decode(data, i)
            v, i = _decode(data, i)
            out[k] = v
        return out, i + 1
    if c.isdigit():
        colon = data.index(b":", i)
        n = int(data[i:colon])
        start = colon + 1
        return data[start:start + n], start + n
    raise ValueError("invalid bencode at %d" % i)


def torrent_info(torrent_bytes):
    """Return (name, files, multi) where files = [(path, size)] in original torrent order.

    For a multi-file torrent `path` is relative to the root folder `name`;
    the full path on disk (and in Elementum's /files URL) is name + '/' + path.
    For a single-file torrent files = [(name, size)] and the full path is just name.
    """
    info = decode(torrent_bytes)[b"info"]
    name = (info.get(b"name.utf-8") or info[b"name"]).decode("utf-8", "replace")
    if b"files" not in info:
        return name, [(name, info.get(b"length", 0))], False
    files = []
    for f in info[b"files"]:
        parts = f.get(b"path.utf-8") or f[b"path"]
        files.append(("/".join(p.decode("utf-8", "replace") for p in parts), f.get(b"length", 0)))
    return name, files, True


def torrent_file_paths(torrent_bytes):
    """Return file paths (relative to the torrent root, '/'-joined) in original torrent order.

    The position in this list is what Elementum calls `oindex`.
    """
    info = decode(torrent_bytes)[b"info"]
    if b"files" not in info:
        return [info[b"name"].decode("utf-8", "replace")]
    paths = []
    for f in info[b"files"]:
        parts = f.get(b"path.utf-8") or f[b"path"]
        paths.append("/".join(p.decode("utf-8", "replace") for p in parts))
    return paths
