# services/spotify_helpers.py

from __future__ import annotations

from typing import List, Dict, Optional, Iterable
from collections import defaultdict

DEFAULT_COUNTRY = "GB"  # territory to use for track availability


def get_artist_genres(sp, artist_id: str) -> List[str]:
    """
    Return up to 5 genres for a Spotify artist. Safe and quiet on errors.
    """
    try:
        if not artist_id:
            return []
        artist = sp.artist(artist_id)
        return (artist.get("genres") or [])[:5]
    except Exception:
        return []


def _normalize_track(tr: dict) -> Dict:
    """
    Convert a Spotify track object into a compact dict used by the recommender.
    """
    if not tr:
        return {}
    artists = tr.get("artists") or []
    a0 = artists[0] if artists else {}
    return {
        "id": tr.get("id"),
        "name": tr.get("name"),
        "artist": a0.get("name"),
        "artist_id": a0.get("id"),
        "preview_url": tr.get("preview_url"),
    }


def get_genre_playlists(sp, genres: Iterable[str], per_genre: int = 2) -> List[str]:
    """
    For each genre term, search Spotify playlists and collect a few playlist IDs.
    """
    pid_set = set()
    for g in (genres or []):
        try:
            res = sp.search(q=str(g), type="playlist", limit=max(1, per_genre))
            items = res.get("playlists", {}).get("items", []) or []
            for p in items:
                pid = p.get("id")
                if pid:
                    pid_set.add(pid)
        except Exception:
            # ignore search failures for a single term
            continue
    return list(pid_set)


def get_playlist_tracks(sp, playlist_id: str, limit: int = 50, country: str = DEFAULT_COUNTRY) -> List[Dict]:
    """
    Fetch up to `limit` tracks from a playlist. Returns normalized track dicts.
    """
    out: List[Dict] = []
    if not playlist_id or limit <= 0:
        return out

    try:
        page = sp.playlist_tracks(playlist_id, limit=min(50, limit), market=country)
        while page and len(out) < limit:
            for it in page.get("items", []) or []:
                tr = (it or {}).get("track") or {}
                nt = _normalize_track(tr)
                if nt.get("id"):  # skip local/none
                    out.append(nt)
                    if len(out) >= limit:
                        break
            # No need to deep-paginate for this use case; stop after first page
            break
    except Exception:
        return out

    return out


def build_candidate_pool(
    sp,
    genres: Iterable[str],
    per_genre: int = 5,
    per_playlist: int = 50,
    seed_id: Optional[str] = None,
    cap: int = 200,
    per_artist_limit: int = 5,
    country: str = DEFAULT_COUNTRY) -> List[Dict]:

    """
    Build a diversified candidate pool from genre playlists.
    - De-dupes tracks
    - Caps per-artist frequency
    - Skips the seed track
    """
    pool: List[Dict] = []
    if cap <= 0:
        return pool

    pids = get_genre_playlists(sp, genres, per_genre=per_genre)
    seen_tracks = set([seed_id] if seed_id else [])
    artist_counts = defaultdict(int)

    for pid in pids:
        tracks = get_playlist_tracks(sp, pid, limit=per_playlist, country=country)
        for t in tracks:
            tid = t.get("id")
            aid = t.get("artist_id") or (t.get("artist") or "").lower()
            if not tid or tid in seen_tracks:
                continue
            if aid and artist_counts[aid] >= per_artist_limit:
                continue

            seen_tracks.add(tid)
            artist_counts[aid] += 1
            pool.append(t)

            if len(pool) >= cap:
                return pool

    return pool


# (Optional) If you ever re-enable text seed inputs, keep a parser here:
# import re
# TRACK_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")
# def parse_track_id(seed: str) -> Optional[str]:
#     if not isinstance(seed, str):
#         return None
#     s = seed.strip()
#     if TRACK_ID_RE.fullmatch(s):
#         return s
#     if s.startswith("spotify:track:"):
#         return s.split(":")[-1]
#     if "open.spotify.com/track/" in s:
#         try:
#             return s.split("track/")[1].split("?")[0]
#         except Exception:
#             return None
#     return None
