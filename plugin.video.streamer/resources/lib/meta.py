# -*- coding: utf-8 -*-
"""Film and series information from TMDB (themoviedb.org), looked up by IMDb id.

Pure Python (no Kodi imports) so it can be tested outside Kodi.

    /3/find/<tt...>?external_source=imdb_id   IMDb id -> TMDB movie / show (or the show of an episode)
    /3/movie/<id>, /3/tv/<id>                  details in the wanted language, with credits

Titles and genres fall back to the original by TMDB itself. An empty overview in the wanted
language is filled from English, so a lesser-known film still gets a description.
The key may be a v3 API key or a v4 read access token (Bearer).
TMDB has only its own rating, so the IMDb rating comes from Cinemeta (Stremio's public
catalogue of IMDb data, no key needed); without it the IMDb rating is just left out.
Answers are cached on disk: found titles for CACHE_DAYS, unknown ones for MISS_DAYS.
"""
import json
import os
import time
import urllib.error

from . import net

API = "https://api.themoviedb.org/3/"
CINEMETA = "https://v3-cinemeta.strem.io/meta/%s/%s.json"
IMAGE = "https://image.tmdb.org/t/p/"
FALLBACK_LANG = "en-US"
CACHE_DAYS = 30
MISS_DAYS = 3
MAX_CAST = 15
WORKERS = 8


class AuthError(Exception):
    """The TMDB key was refused."""


class Tmdb(object):
    def __init__(self, key, lang="bg-BG", cache_dir=None):
        self.key = (key or "").strip()
        self.lang = lang or "bg-BG"
        self.cache_dir = os.path.join(cache_dir, "tmdb") if cache_dir else None

    # ---------------------------------------------------------- http

    def _get(self, path, **params):
        headers = {"Accept": "application/json"}
        if self.key.startswith("eyJ"):  # v4 read access token (a JWT)
            headers["Authorization"] = "Bearer " + self.key
        else:
            params["api_key"] = self.key
        try:
            return net.get_json(API + path, params, headers, timeout=15)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise AuthError("TMDB refused the key")
            if e.code == 404:
                return None
            raise

    # ---------------------------------------------------------- cache

    def _cache_file(self, imdb):
        return os.path.join(self.cache_dir, "%s_%s.json" % (self.lang, imdb)) if self.cache_dir else None

    def _cached(self, imdb):
        path = self._cache_file(imdb)
        if not path or not os.path.exists(path):
            return False, None
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return False, None
        if data and "imdb_rating" not in data:
            return False, None  # cached before the IMDb rating was added
        days = CACHE_DAYS if data else MISS_DAYS
        if time.time() - os.path.getmtime(path) > days * 86400:
            return False, None
        return True, data

    def _store(self, imdb, data):
        path = self._cache_file(imdb)
        if not path:
            return
        try:
            if not os.path.isdir(self.cache_dir):
                os.makedirs(self.cache_dir)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass

    # ---------------------------------------------------------- lookup

    def lookup(self, imdb):
        """Info for one IMDb id (tt...), or None when TMDB does not know it.

        Raises AuthError for a bad key; other network errors propagate and are not cached.
        """
        imdb = (imdb or "").strip()
        if not self.key or not imdb.startswith("tt"):
            return None
        hit, data = self._cached(imdb)
        if hit:
            return data
        data = self._fetch(imdb)
        self._store(imdb, data)
        return data

    def lookup_many(self, imdbs):
        """{imdb: info} for several ids, fetched in parallel. Failures are left out."""
        from concurrent.futures import ThreadPoolExecutor
        wanted = sorted(set(i for i in imdbs if i and i.startswith("tt")))
        if not wanted or not self.key:
            return {}
        result = {}
        errors = []

        def one(imdb):
            try:
                result[imdb] = self.lookup(imdb)
            except AuthError as e:
                errors.append(e)
            except Exception:
                pass

        with ThreadPoolExecutor(max_workers=min(WORKERS, len(wanted))) as pool:
            list(pool.map(one, wanted))
        if errors:
            raise errors[0]
        return {k: v for k, v in result.items() if v}

    def _fetch(self, imdb):
        found = self._get("find/" + imdb, external_source="imdb_id", language=self.lang) or {}
        if found.get("movie_results"):
            kind, tmdb_id = "movie", found["movie_results"][0]["id"]
        elif found.get("tv_results"):
            kind, tmdb_id = "tv", found["tv_results"][0]["id"]
        elif found.get("tv_episode_results"):
            kind, tmdb_id = "tv", found["tv_episode_results"][0]["show_id"]
        elif found.get("tv_season_results"):
            kind, tmdb_id = "tv", found["tv_season_results"][0]["show_id"]
        else:
            return None
        d = self._get("%s/%s" % (kind, tmdb_id), language=self.lang, append_to_response="credits")
        if not d:
            return None
        plot = d.get("overview") or ""
        tagline = d.get("tagline") or ""
        if not plot and not self.lang.startswith("en"):
            en = self._get("%s/%s" % (kind, tmdb_id), language=FALLBACK_LANG) or {}
            plot = en.get("overview") or ""
        info = _info(kind, tmdb_id, imdb, d, plot, tagline)
        info["imdb_rating"], info["imdb_votes"] = imdb_rating(imdb, kind)
        return info


def imdb_rating(imdb, kind="movie"):
    """(rating, votes) on IMDb from Cinemeta; (0.0, 0) when it is not known or not reachable."""
    try:
        data = net.get_json(CINEMETA % ("movie" if kind == "movie" else "series", imdb), timeout=10)
        m = (data or {}).get("meta") or {}
        rating = float(m.get("imdbRating") or 0)
        votes = int(str(m.get("imdbVotes") or "0").replace(",", "") or 0)
        return rating, votes
    except Exception:
        return 0.0, 0


def _image(path, size):
    return IMAGE + size + path if path else ""


def _year(date):
    return int(date[:4]) if date and date[:4].isdigit() else 0


def _info(kind, tmdb_id, imdb, d, plot, tagline):
    movie = kind == "movie"
    runtime = d.get("runtime") if movie else (d.get("episode_run_time") or [0])[0]
    cast = []
    for c in ((d.get("credits") or {}).get("cast") or [])[:MAX_CAST]:
        cast.append({"name": c.get("name") or "", "role": c.get("character") or "",
                     "order": c.get("order") or 0, "thumb": _image(c.get("profile_path"), "w185")})
    crew = (d.get("credits") or {}).get("crew") or []
    directors = [c.get("name") for c in crew if c.get("job") == "Director"]
    if not movie:
        directors = directors or [c.get("name") for c in d.get("created_by") or []]
    return {
        "kind": kind,
        "tmdb": tmdb_id,
        "imdb": imdb,
        "title": d.get("title") or d.get("name") or "",
        "original_title": d.get("original_title") or d.get("original_name") or "",
        "plot": plot,
        "tagline": tagline,
        "year": _year(d.get("release_date") or d.get("first_air_date") or ""),
        "premiered": d.get("release_date") or d.get("first_air_date") or "",
        "genres": [g.get("name") for g in d.get("genres") or [] if g.get("name")],
        "rating": float(d.get("vote_average") or 0),
        "votes": int(d.get("vote_count") or 0),
        "duration": int(runtime or 0) * 60,
        "countries": [c.get("name") for c in d.get("production_countries") or [] if c.get("name")],
        "studios": [c.get("name") for c in (d.get("production_companies") or d.get("networks") or [])
                    if c.get("name")][:3],
        "directors": [n for n in directors if n],
        "cast": cast,
        "poster": _image(d.get("poster_path"), "w500"),
        "fanart": _image(d.get("backdrop_path"), "w1280"),
    }
