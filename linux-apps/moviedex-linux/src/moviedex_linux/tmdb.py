"""TMDB v3 API client with SQLite caching and keyless offline showcase fallback.

Directly talks to https://api.themoviedb.org/3 over HTTPS (no proxy, no localhost server).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import requests

from .db import Database

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMG_BASE = "https://image.tmdb.org/t/p"

MOVIE_GENRES: list[tuple[int, str]] = [
    (28, "Action"),
    (878, "Sci-Fi"),
    (35, "Comedy"),
    (18, "Drama"),
    (27, "Horror"),
    (16, "Animation"),
]

TV_GENRES: list[tuple[int, str]] = [
    (10759, "Action & Adventure"),
    (10765, "Sci-Fi & Fantasy"),
    (35, "Comedy"),
    (18, "Drama"),
    (9648, "Mystery"),
    (16, "Animation"),
]

# Shown cleanly only when no TMDB API key is configured yet so the UI still looks
# great out of the box and explains how to unlock the full live catalog.
DEMO_ITEMS: list[dict[str, Any]] = [
    {
        "id": 990001,
        "type": "movie",
        "title": "Big Buck Bunny",
        "description": (
            "Open-source animated short film from the Blender Foundation. "
            "Use this built-in sample to test the native embedded libmpv player immediately, "
            "or add a free TMDB API key in Settings to browse the full live catalog."
        ),
        "poster": "",
        "backdrop": "",
        "logo": "",
        "rating": 8.2,
        "release_date": "2008-04-10",
        "language": "en",
        "genres": ["Animation", "Comedy", "Open Source"],
        "demo_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4",
        "is_demo": True,
    },
    {
        "id": 990002,
        "type": "movie",
        "title": "Sintel",
        "description": (
            "Blender Open Movie Project fantasy short. Click Play Sample to test "
            "smooth hardware-accelerated playback directly inside MovieDex Linux (no localhost server)."
        ),
        "poster": "",
        "backdrop": "",
        "logo": "",
        "rating": 8.4,
        "release_date": "2010-09-27",
        "language": "en",
        "genres": ["Animation", "Fantasy", "Adventure"],
        "demo_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/Sintel.mp4",
        "is_demo": True,
    },
    {
        "id": 990003,
        "type": "movie",
        "title": "Tears of Steel",
        "description": (
            "Sci-fi short film shot in Amsterdam combining live action and VFX by Blender Institute. "
            "Great for testing 1080p streaming, seeking, volume, and fullscreen controls."
        ),
        "poster": "",
        "backdrop": "",
        "logo": "",
        "rating": 7.6,
        "release_date": "2012-09-26",
        "language": "en",
        "genres": ["Sci-Fi", "Action", "Open Source"],
        "demo_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/TearsOfSteel.mp4",
        "is_demo": True,
    },
    {
        "id": 990004,
        "type": "movie",
        "title": "Elephants Dream",
        "description": (
            "The world's first open movie, created completely with free and open-source software."
        ),
        "poster": "",
        "backdrop": "",
        "logo": "",
        "rating": 7.1,
        "release_date": "2006-03-24",
        "language": "en",
        "genres": ["Animation", "Sci-Fi", "Open Source"],
        "demo_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/ElephantsDream.mp4",
        "is_demo": True,
    },
]


def img_url(path: str | None, size: str = "w342") -> str:
    if not path:
        return ""
    if path.startswith(("http://", "https://")):
        return path
    return f"{TMDB_IMG_BASE}/{size}{path}"


def _is_released(raw: dict[str, Any], media_type: str) -> bool:
    date_str = raw.get("release_date") if media_type == "movie" else raw.get("first_air_date")
    if not date_str:
        return True
    try:
        return date.fromisoformat(date_str[:10]) <= date.today()
    except ValueError:
        return True


def normalize_item(raw: dict[str, Any], fallback_type: str = "movie") -> dict[str, Any]:
    media_type = str(raw.get("media_type") or fallback_type)
    genres_raw = raw.get("genres") or []
    genres = [g["name"] if isinstance(g, dict) else str(g) for g in genres_raw]
    seasons = []
    for s in raw.get("seasons") or []:
        if isinstance(s, dict):
            seasons.append(
                {
                    "id": s.get("id"),
                    "season_number": int(s.get("season_number", 0)),
                    "name": s.get("name") or f"Season {s.get('season_number', 0)}",
                    "episode_count": int(s.get("episode_count", 0)),
                    "air_date": s.get("air_date") or "",
                    "poster": img_url(s.get("poster_path"), "w342"),
                }
            )
    return {
        "id": int(raw["id"]),
        "type": media_type,
        "title": str(raw.get("title") or raw.get("name") or "Untitled"),
        "description": str(raw.get("overview") or ""),
        "poster": img_url(raw.get("poster_path"), "w342"),
        "backdrop": img_url(raw.get("backdrop_path"), "w1280"),
        "logo": "",
        "rating": round(float(raw.get("vote_average") or 0.0), 1),
        "release_date": str(raw.get("release_date") or raw.get("first_air_date") or ""),
        "language": str(raw.get("original_language") or "en"),
        "runtime": int(raw.get("runtime") or 0) if raw.get("runtime") else 0,
        "tagline": str(raw.get("tagline") or ""),
        "genres": genres,
        "seasons": seasons,
    }


class TMDBError(RuntimeError):
    """Raised on TMDB API failures."""


class TMDBClient:
    """Thread-safe TMDB v3 API client with SQLite caching."""

    def __init__(self, db: Database, api_key: str = "", region: str = "US") -> None:
        self.db = db
        self.api_key = api_key.strip()
        self.region = (region or "US").upper()
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json", "User-Agent": "MovieDex-Linux/1.0"})

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def _get(self, path: str, params: dict[str, Any] | None = None, cache_ttl: int = 3600 * 6) -> dict[str, Any]:
        if not self.has_key:
            raise TMDBError("No TMDB API key configured. Add a free key in Settings.")

        query: dict[str, Any] = dict(params or {})
        cache_key = f"tmdb:{path}?{sorted(query.items())}"
        if cache_ttl > 0:
            cached = self.db.cache_get(cache_key)
            if isinstance(cached, dict):
                return cached

        headers: dict[str, str] = {}
        # Support both v3 API keys (short hex) and v4 Read Access Tokens (JWT starting with eyJ)
        if self.api_key.startswith("eyJ") and "." in self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        else:
            query["api_key"] = self.api_key

        url = f"{TMDB_BASE_URL}{path}"
        try:
            resp = self._session.get(url, params=query, headers=headers, timeout=15)
        except requests.RequestException as exc:
            stale = self.db.cache_get(cache_key, allow_expired=True)
            if isinstance(stale, dict):
                return stale
            raise TMDBError(f"Network error contacting TMDB: {exc}") from exc

        if resp.status_code == 401:
            raise TMDBError("Invalid TMDB API key (401 Unauthorized). Check Settings.")
        if resp.status_code >= 400:
            stale = self.db.cache_get(cache_key, allow_expired=True)
            if isinstance(stale, dict):
                return stale
            raise TMDBError(f"TMDB API returned HTTP {resp.status_code}.")

        try:
            data = resp.json()
        except ValueError as exc:
            raise TMDBError("Invalid JSON response from TMDB.") from exc

        if cache_ttl > 0 and isinstance(data, dict):
            self.db.cache_set(cache_key, data, ttl_seconds=cache_ttl)
        return data

    def test_key(self) -> tuple[bool, str]:
        if not self.has_key:
            return False, "API key is empty."
        try:
            self._get("/configuration", cache_ttl=0)
            return True, "TMDB API key is valid and connected."
        except TMDBError as exc:
            return False, str(exc)

    def get_trending(self, media_type: str = "movie") -> list[dict[str, Any]]:
        if not self.has_key:
            return list(DEMO_ITEMS) if media_type == "movie" else []
        data = self._get(f"/trending/{media_type}/day", {"language": "en-US"})
        items = [
            normalize_item(r, media_type)
            for r in data.get("results", [])
            if r.get("poster_path") and _is_released(r, media_type)
        ]
        return items

    def get_popular(self, media_type: str = "movie", page: int = 1) -> list[dict[str, Any]]:
        if not self.has_key:
            return list(DEMO_ITEMS) if media_type == "movie" else []
        data = self._get(
            f"/discover/{media_type}",
            {
                "language": "en-US",
                "sort_by": "popularity.desc",
                "include_adult": "false",
                "page": page,
            },
        )
        return [
            normalize_item(r, media_type)
            for r in data.get("results", [])
            if r.get("poster_path") and _is_released(r, media_type)
        ]

    def get_top_rated(self, media_type: str = "movie", page: int = 1) -> list[dict[str, Any]]:
        if not self.has_key:
            return list(reversed(DEMO_ITEMS)) if media_type == "movie" else []
        data = self._get(f"/{media_type}/top_rated", {"language": "en-US", "page": page})
        return [
            normalize_item(r, media_type)
            for r in data.get("results", [])
            if r.get("poster_path")
        ]

    def get_by_genre(self, media_type: str, genre_id: int, page: int = 1) -> list[dict[str, Any]]:
        if not self.has_key:
            return []
        data = self._get(
            f"/discover/{media_type}",
            {
                "with_genres": genre_id,
                "language": "en-US",
                "sort_by": "popularity.desc",
                "include_adult": "false",
                "page": page,
            },
        )
        return [
            normalize_item(r, media_type)
            for r in data.get("results", [])
            if r.get("poster_path") and r.get("backdrop_path") and _is_released(r, media_type)
        ]

    def get_details(self, media_type: str, tmdb_id: int) -> dict[str, Any]:
        for d in DEMO_ITEMS:
            if d["id"] == tmdb_id and d["type"] == media_type:
                return dict(d)
        data = self._get(
            f"/{media_type}/{tmdb_id}",
            {
                "language": "en-US",
                "append_to_response": "videos,credits,recommendations,watch/providers,images",
                "include_image_language": "en,null",
            },
            cache_ttl=3600 * 12,
        )
        item = normalize_item(data, media_type)

        # Logo lookup
        logos = (data.get("images") or {}).get("logos") or []
        chosen_logo = ""
        for lg in logos:
            if lg.get("iso_639_1") == "en" and lg.get("file_path", "").endswith(".png"):
                chosen_logo = img_url(lg["file_path"], "w500")
                break
        if not chosen_logo and logos:
            chosen_logo = img_url(logos[0].get("file_path"), "w500")
        item["logo"] = chosen_logo

        # Trailers / teasers
        videos = []
        for v in (data.get("videos") or {}).get("results") or []:
            if v.get("site") == "YouTube" and v.get("key"):
                videos.append(
                    {
                        "name": v.get("name") or "Trailer",
                        "type": v.get("type") or "Trailer",
                        "official": bool(v.get("official")),
                        "key": v["key"],
                        "url": f"https://www.youtube.com/watch?v={v['key']}",
                    }
                )
        videos.sort(key=lambda v: (v["type"] != "Trailer", not v["official"]))
        item["videos"] = videos

        # Top cast
        cast = []
        for c in ((data.get("credits") or {}).get("cast") or [])[:10]:
            cast.append(
                {
                    "name": c.get("name") or "",
                    "character": c.get("character") or "",
                    "profile": img_url(c.get("profile_path"), "w185"),
                }
            )
        item["cast"] = cast

        # Recommendations
        recs = [
            normalize_item(r, media_type)
            for r in ((data.get("recommendations") or {}).get("results") or [])[:16]
            if r.get("poster_path")
        ]
        item["recommendations"] = recs

        # Where to Watch (JustWatch / TMDB Watch Providers)
        wp_root = ((data.get("watch/providers") or {}).get("results") or {})
        wp = wp_root.get(self.region) or wp_root.get("US") or {}
        providers: dict[str, list[dict[str, str]]] = {}
        for bucket in ("flatrate", "free", "ads", "rent", "buy"):
            entries = wp.get(bucket) or []
            if entries:
                providers[bucket] = [
                    {
                        "name": e.get("provider_name") or "",
                        "logo": img_url(e.get("logo_path"), "w92"),
                    }
                    for e in entries[:8]
                ]
        item["watch_providers"] = providers
        item["watch_link"] = wp.get("link") or ""
        return item

    def get_season_episodes(self, tv_id: int, season_number: int) -> list[dict[str, Any]]:
        data = self._get(f"/tv/{tv_id}/season/{season_number}", {"language": "en-US"}, cache_ttl=3600 * 12)
        episodes = []
        for ep in data.get("episodes") or []:
            episodes.append(
                {
                    "id": ep.get("id"),
                    "episode_number": int(ep.get("episode_number", 0)),
                    "season_number": int(ep.get("season_number", season_number)),
                    "name": ep.get("name") or f"Episode {ep.get('episode_number', 0)}",
                    "overview": ep.get("overview") or "",
                    "air_date": ep.get("air_date") or "",
                    "runtime": int(ep.get("runtime") or 0) if ep.get("runtime") else 0,
                    "still": img_url(ep.get("still_path"), "w342"),
                    "rating": round(float(ep.get("vote_average") or 0.0), 1),
                }
            )
        return episodes

    def search_multi(self, query: str, media_filter: str = "all") -> list[dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        if not self.has_key:
            ql = q.lower()
            return [d for d in DEMO_ITEMS if ql in d["title"].lower() or ql in d["description"].lower()]

        endpoint = "/search/multi"
        if media_filter == "movie":
            endpoint = "/search/movie"
        elif media_filter == "tv":
            endpoint = "/search/tv"

        data = self._get(
            endpoint,
            {"query": q, "language": "en-US", "include_adult": "false", "page": 1},
            cache_ttl=900,
        )
        results = []
        for r in data.get("results", []):
            mt = r.get("media_type") or (media_filter if media_filter in ("movie", "tv") else "movie")
            if mt not in ("movie", "tv"):
                continue
            if not r.get("poster_path"):
                continue
            results.append(normalize_item(r, mt))
        return results
