# -*- coding: utf-8 -*-
"""The Stremio add-on as a plain WSGI app (no dependencies): Vercel runs it, and so does local.py.

    /                                        -> /configure
    [/<config>]/configure                    settings page that builds the install link
    [/<config>]/manifest.json
    [/<config>]/catalog/<type>/<id>[/<extra>].json
    [/<config>]/meta/<type>/<id>.json
    [/<config>]/stream/<type>/<id>.json
    [/<config>]/subtitles/<type>/<id>[/<extra>].json
    [/<config>]/sub/<token>.srt              one subtitle file, converted to UTF-8
    /logo.png

<config> is the user's settings as url-safe base64 JSON (see common.DEFAULTS): Stremio keeps it
as part of the add-on URL, so every request carries it.
"""
import json
import os
import traceback
import urllib.parse

from . import catalogs, streams, subs, tv, youtube
from .common import BG_PREFIX, DEFAULTS, HERE, KODI_ADDON, VERSION, log, parse_config, plain_id

RESOURCES = ("manifest.json", "catalog", "meta", "stream", "subtitles", "sub", "configure", "logo.png")
# seconds Vercel's CDN (s-maxage) and Stremio (max-age) may keep an answer
CACHE = {"manifest": 3600, "catalog": 3600, "meta": 6 * 3600, "live": 300, "stream": 1800, "subtitles": 6 * 3600,
         "sub": 7 * 86400}
ERROR_CACHE = 60


class NotFound(Exception):
    pass


def manifest(cfg, base):
    return {
        "id": "org.bradara.streamer",
        "version": VERSION,
        "name": "Streamer",
        "description": "Филми, сериали, музика, концерти, аудиокниги, телевизия и радио на живо: торенти от The Pirate Bay, "
                       "YTS, EZTV, rutor.info и Internet Archive и български субтитри (subs.sab.bz, subsunacs.net, subsbg.com, "
                       "OpenSubtitles, SubSource). Информация на български от TMDB.",
        "logo": base + "/logo.png",
        "resources": [
            "catalog",
            {"name": "meta", "types": ["movie", "series", "tv", "channel"], "idPrefixes": ["streamer:", BG_PREFIX]},
            {"name": "stream", "types": ["movie", "series", "tv", "channel"], "idPrefixes": ["tt", "streamer:", BG_PREFIX]},
            {"name": "subtitles", "types": ["movie", "series"], "idPrefixes": ["tt", "streamer:", BG_PREFIX]},
        ],
        "types": ["movie", "series", "tv", "channel"],
        "idPrefixes": ["tt", "streamer:", BG_PREFIX],
        "catalogs": catalogs.manifest_catalogs(cfg) + tv.manifest_catalogs(cfg)
        + youtube.manifest_catalogs(cfg),
        "behaviorHints": {"configurable": True, "configurationRequired": False},
    }


REWRITE_TARGET = "/api/index"
PATH_PARAM = "__path="


def _raw_path(environ):
    """The path Stremio asked for, still percent-encoded.

    On Vercel every request is rewritten to /api/index (vercel.json) and the function sees that
    path; the original one comes along as ?__path=/<path>. Vercel may or may not percent-encode
    it again, and a raw '&' (subtitle extras: filename=..&videoSize=..) may look like the start of
    another parameter, so everything after __path= is taken.
    """
    path = environ.get("RAW_URI") or environ.get("REQUEST_URI") or environ.get("PATH_INFO") or "/"
    path = path.split("?", 1)[0]
    try:
        path = path.encode("latin-1").decode("utf-8")  # PEP 3333 hands strings over as latin-1
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    query = environ.get("QUERY_STRING") or ""
    if path.rstrip("/").startswith(REWRITE_TARGET) or query.startswith(PATH_PARAM) \
            or ("&" + PATH_PARAM) in query:
        start = query.find(PATH_PARAM)
        if start >= 0:
            value = query[start + len(PATH_PARAM):]
            if value[:3].lower() == "%2f" or ("/" not in value and "%2f" in value.lower()):
                value = urllib.parse.unquote(value)  # Vercel encoded the whole path once more
            try:
                value = value.encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
            return "/" + value.lstrip("/")
        return "/"
    return path


def _segments(environ):
    """Path segments, percent-decoded once."""
    return [urllib.parse.unquote(s) for s in _raw_path(environ).split("/") if s]


def _extra(text):
    text = text[:-5] if text.endswith(".json") else text
    return dict(urllib.parse.parse_qsl(text, keep_blank_values=True))


def _strip_json(text):
    return text[:-5] if text.endswith(".json") else text


def _base_url(environ):
    proto = environ.get("HTTP_X_FORWARDED_PROTO") or environ.get("wsgi.url_scheme") or "https"
    host = environ.get("HTTP_X_FORWARDED_HOST") or environ.get("HTTP_HOST") or "localhost"
    return "%s://%s" % (proto.split(",")[0].strip(), host.split(",")[0].strip())


def _json(data, kind):
    return "200 OK", "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8"), \
        CACHE.get(kind, 0)


def route(environ):
    segs = _segments(environ)
    if not segs:
        return "302 Found", None, b"", 0
    cfg_seg = ""
    if segs[0] not in RESOURCES:
        cfg_seg = segs.pop(0)
    cfg = parse_config(cfg_seg)
    base = _base_url(environ)
    base_cfg = base + ("/" + cfg_seg if cfg_seg else "")
    if not segs:
        segs = ["configure"]
    res = segs[0]

    if res == "manifest.json":
        return _json(manifest(cfg, base), "manifest")
    if res == "configure":
        return "200 OK", "text/html; charset=utf-8", configure_page(cfg, cfg_seg), 0
    if res == "logo.png":
        with open(os.path.join(KODI_ADDON, "resources", "icon.png"), "rb") as fh:
            return "200 OK", "image/png", fh.read(), 7 * 86400
    if res == "sub" and len(segs) >= 2:
        got = subs.fetch(segs[1].rsplit(".", 1)[0], cfg)
        if not got:
            raise NotFound()
        text, ext = got
        ctype = "text/vtt" if ext == "vtt" else "application/x-subrip" if ext == "srt" else "text/plain"
        return "200 OK", ctype + "; charset=utf-8", text.encode("utf-8"), CACHE["sub"]
    if len(segs) < 3:
        raise NotFound()
    type_, rid = segs[1], _strip_json(segs[2])
    extra = _extra("/".join(segs[3:])) if len(segs) > 3 else {}

    if res == "catalog":
        try:
            if type_ == "tv":
                metas = tv.catalog(rid, extra, cfg)
            elif type_ == "channel":
                metas = youtube.catalog(rid, extra, cfg)
            else:
                metas = catalogs.catalog(type_, rid, extra, cfg)
            return _json({"metas": metas}, "catalog")
        except Exception:
            log("catalog %s %s: %s" % (rid, extra, traceback.format_exc()))
            return "200 OK", "application/json", b'{"metas":[]}', ERROR_CACHE
    if res == "meta":
        if not rid.startswith(("streamer:", BG_PREFIX)):
            raise NotFound()
        if rid.startswith(tv.PREFIX):
            return _json({"meta": tv.meta(rid, cfg)}, "meta")
        if rid.startswith(youtube.PREFIX):
            page = youtube.meta(rid)
            if not page:
                raise NotFound()
            return _json({"meta": page}, "live")
        return _json({"meta": catalogs.meta(type_, rid, cfg)}, "meta")
    if res == "stream":
        if rid.startswith(tv.PREFIX):
            return _json({"streams": tv.streams(rid, cfg)}, "stream")
        if rid.startswith(youtube.PREFIX):
            return _json({"streams": youtube.streams(rid)}, "live")
        return _json({"streams": streams.streams(type_, plain_id(rid), cfg)}, "stream")
    if res == "subtitles":
        try:
            return _json({"subtitles": subs.search(type_, plain_id(rid), extra, cfg, base_cfg)}, "subtitles")
        except Exception:
            log("subtitles %s: %s" % (rid, traceback.format_exc()))
            return "200 OK", "application/json", b'{"subtitles":[]}', ERROR_CACHE
    raise NotFound()


def configure_page(cfg, cfg_seg):
    with open(os.path.join(HERE, "configure.html"), encoding="utf-8") as fh:
        page = fh.read()
    current = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
    data = json.dumps({"config": current, "version": VERSION}, ensure_ascii=False).replace("</", "<\\/")
    return page.replace("/*STATE*/null", data).encode("utf-8")


def app(environ, start_response):
    headers = [
        ("Access-Control-Allow-Origin", "*"),
        ("Access-Control-Allow-Headers", "*"),
        ("Access-Control-Allow-Methods", "GET, OPTIONS"),
    ]
    if environ.get("REQUEST_METHOD") == "OPTIONS":
        start_response("204 No Content", headers)
        return [b""]
    try:
        status, ctype, body, max_age = route(environ)
        if status.startswith("302"):
            headers.append(("Location", "/configure"))
    except NotFound:
        seen = {"err": "not found", "path": _raw_path(environ)[:300], "path_info": environ.get("PATH_INFO", "")[:300],
                "query": environ.get("QUERY_STRING", "")[:300]}
        status, ctype, max_age = "404 Not Found", "application/json", ERROR_CACHE
        body = json.dumps(seen).encode("utf-8")
    except Exception:
        log("%s: %s" % (environ.get("PATH_INFO"), traceback.format_exc()))
        status, ctype, body, max_age = "500 Internal Server Error", "application/json", b'{"err":"error"}', 0
    if ctype:
        headers.append(("Content-Type", ctype))
    if max_age:
        headers.append(("Cache-Control", "public, max-age=%d, s-maxage=%d, stale-while-revalidate=%d"
                        % (max_age, max_age, max_age * 4)))
    else:
        headers.append(("Cache-Control", "no-store"))
    headers.append(("Content-Length", str(len(body))))
    start_response(status, headers)
    return [body]
