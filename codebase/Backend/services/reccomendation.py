# services/reccomendation.py

from __future__ import annotations

import re
from typing import List, Dict, Optional
from collections import defaultdict

from services.spotify_helpers import (
    get_artist_genres,
    build_candidate_pool,
    DEFAULT_COUNTRY,
)
from services.features import analyze_from_youtube, cosine_similarity
import local_cache as cache


__all__ = ["recommend_from_track_id", "TRACK_ID_RE", "cap_per_artist"]

# 22-char Spotify track ID
TRACK_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")


def _primary_artist_key(artist_str: str) -> str:
    """
    Normalize artist strings to a single 'primary' artist key so that
    collabs like 'Artist A & B', 'Artist A feat. B', 'Artist A x B'
    all count under 'artist a' for per-artist caps.
    """
    if not artist_str:
        return "unknown"
    s = artist_str.strip().lower()

    # Replace common joiners with a comma (acts as a uniform splitter)
    # Include various spacing/punctuation variants
    joiners = [
        " feat. ", " featuring ", " ft. ", " with ", " and ", " & ",
        " x ", " × ", " + ",  # common collab tokens
    ]
    for sep in joiners:
        s = s.replace(sep, ",")

    # Also normalize any remaining separators to comma
    s = s.replace(";", ",").replace("/", ",").replace("|", ",")

    # Collapse whitespace and multiple commas
    parts = [p.strip() for p in s.split(",") if p and p.strip()]
    return parts[0] if parts else "unknown"


def cap_per_artist(ranked_items: List[Dict], top_k: int, max_per_artist: int = 5) -> List[Dict]:
    """
    Take items in ranked order, keeping at most `max_per_artist` per (primary) artist.
    Stop when we have `top_k` items or we run out.
    """
    out: List[Dict] = []
    counts: Dict[str, int] = defaultdict(int)

    for t in ranked_items:
        ak = _primary_artist_key(t.get("artist", ""))
        if counts[ak] >= max_per_artist:
            continue
        out.append(t)
        counts[ak] += 1
        if len(out) >= top_k:
            break
    return out


def recommend_from_track_id(
    sp,
    track_id: str,
    top_k: int = 20,
    country: str = DEFAULT_COUNTRY,
) -> List[Dict]:
    """
    Build recommendations starting from a concrete Spotify track ID.
    Returns a list of {id, name, artist, score} dictionaries.

    Rules (Spotipy/Web API):
      • track(), search(), playlist_tracks()  -> market=country
      • recommendations()                     -> market=…  (retry without market if needed)
      • artist_top_tracks()                   -> country=…
      • artist_related_artists()              -> no territory param
    """
    # Hard-enforce target size 20 (ignore caller)
    top_k = 20

    tid = (track_id or "").strip()
    if not TRACK_ID_RE.fullmatch(tid):
        raise RuntimeError("Invalid track id (must be 22 characters).")

    # --- 0) Resolve seed track (uses market=)
    trk = sp.track(tid, market=country)
    seed_id = trk["id"]
    seed_name = trk["name"]

    # --- 1) Choose seed artist + genres
    genres: List[str] = []
    seed_artist: Optional[str] = None
    seed_artist_id: Optional[str] = None

    # Prefer an artist that actually has genres
    for a in trk.get("artists", []) or []:
        g = get_artist_genres(sp, a.get("id")) or []
        if g:
            seed_artist = a.get("name")
            seed_artist_id = a.get("id")
            genres = g
            break

    # Default to first credited artist
    if seed_artist_id is None and trk.get("artists"):
        seed_artist_id = trk["artists"][0]["id"]
        seed_artist = trk["artists"][0]["name"]

    # Try related-artist genres if still empty
    if not genres and seed_artist_id:
        try:
            rel = sp.artist_related_artists(seed_artist_id).get("artists", []) or []
            rel_genres = list({gg for ra in rel for gg in ra.get("genres", [])})
            if rel_genres:
                genres = rel_genres[:4]
        except Exception as e:
            print(f"[related] failed: {e}")

    print(f"[seed] {seed_name} — {seed_artist} (id={seed_id}, artist_id={seed_artist_id})")
    print(f"[genres] {genres}")

    # --- 2) Seed features (YouTube/Essentia vector)
    seed_vec = analyze_from_youtube(
        f"{seed_name} {seed_artist or ''}".strip(),
        key=cache.key_for_spotify(seed_id),
        title=seed_name,
        artist=seed_artist or "",
    )
    if seed_vec is None:
        raise RuntimeError("Could not extract features for the seed track.")
    print(f"[seed] features OK: len={len(seed_vec)}")

    # --- 3) Build a broad, diverse candidate pool from genre playlists
    # Keep per-artist tight in the POOL to avoid flooding before ranking.
    candidates: List[Dict] = []
    if genres:
        candidates = build_candidate_pool(
            sp,
            genres,
            per_genre=8,           # widen genre sweep
            per_playlist=100,      # pull deeper per playlist
            seed_id=seed_id,
            cap=300,               # more headroom = better diversity
            per_artist_limit=3,    # prevent any one artist flooding the POOL
            country=country,       # forwarded to playlist_tracks as market=country
        )

    # --- 4) Fallback A: Spotify recommendations by seed track
    if not candidates:
        # First attempt: with market=country
        try:
            rec = sp.recommendations(seed_tracks=[seed_id], limit=100, market=country)
            items = rec.get("tracks", []) or []
            candidates = [
                {
                    "id": t.get("id"),
                    "name": t.get("name"),
                    "artist": ", ".join(a["name"] for a in (t.get("artists") or [])),
                }
                for t in items
                if t.get("id")
            ]
        except Exception as e:
            print(f"[fallback] recommendations (market={country}) failed: {e}")
            candidates = []

        # Second attempt: retry with NO market filter
        if not candidates:
            try:
                rec = sp.recommendations(seed_tracks=[seed_id], limit=100)
                items = rec.get("tracks", []) or []
                candidates = [
                    {
                        "id": t.get("id"),
                        "name": t.get("name"),
                        "artist": ", ".join(a["name"] for a in (t.get("artists") or [])),
                    }
                    for t in items
                    if t.get("id")
                ]
            except Exception as e:
                print(f"[fallback] recommendations (no market) failed: {e}")
                candidates = []

    # --- 5) Fallback B: seed artist + related artists' top tracks (diverse)
    if not candidates and seed_artist_id:
        try:
            seen_b = set()
            # Seed artist top tracks
            tops = sp.artist_top_tracks(seed_artist_id, country=country).get("tracks", []) or []
            for t in tops[:20]:
                tid2 = t.get("id")
                if tid2 and tid2 not in seen_b:
                    seen_b.add(tid2)
                    candidates.append({
                        "id": tid2,
                        "name": t.get("name"),
                        "artist": ", ".join(a["name"] for a in (t.get("artists") or [])),
                    })

            # Related artists' top tracks
            rels = sp.artist_related_artists(seed_artist_id).get("artists", []) or []
            for ra in rels[:20]:
                tt = sp.artist_top_tracks(ra.get("id"), country=country).get("tracks", []) or []
                for t in tt[:10]:
                    tid2 = t.get("id")
                    if tid2 and tid2 not in seen_b:
                        seen_b.add(tid2)
                        candidates.append({
                            "id": tid2,
                            "name": t.get("name"),
                            "artist": ", ".join(a["name"] for a in (t.get("artists") or [])),
                        })
        except Exception as e:
            print(f"[fallback] top-tracks failed: {e}")

    # Hard de-dupe candidate IDs (safety)
    if candidates:
        seen_ids = set()
        deduped = []
        for t in candidates:
            tid2 = t.get("id")
            if tid2 and tid2 not in seen_ids:
                seen_ids.add(tid2)
                deduped.append(t)
        candidates = deduped

    print(f"[candidates] gathered={len(candidates)}")
    if not candidates:
        raise RuntimeError("No candidates found.")

    # --- 6) Score candidates (YouTube vector + cosine sim)
    scored: List[Dict] = []
    attempted = succeeded = 0
    last_err: Optional[str] = None

    for t in candidates:
        attempted += 1
        try:
            vec = analyze_from_youtube(
                f"{t['name']} {t['artist']}",
                key=cache.key_for_spotify(t["id"]),
                title=t["name"],
                artist=t["artist"],
            )
            if vec is None:
                last_err = "feature_extractor returned None"
                continue
            sim = cosine_similarity(seed_vec, vec)
            scored.append({
                "id": t["id"],
                "name": t["name"],
                "artist": t["artist"],
                "score": float(sim),
            })
            succeeded += 1
        except Exception as e:
            last_err = str(e)
            continue

    print(f"[score] attempted={attempted} succeeded={succeeded} kept={len(scored)} last_err={last_err}")
    if not scored:
        raise RuntimeError(f"No features extracted for candidates. attempted={attempted} last_err={last_err}")

    # --- 7) Rank + strict per-artist cap (5), then top-up to fill 20
    ranked = sorted(scored, key=lambda x: x["score"], reverse=True)
    out = cap_per_artist(ranked, top_k=top_k, max_per_artist=5)

    if len(out) < top_k and seed_artist_id:
        have_ids = {t["id"] for t in out}
        counts = defaultdict(int)
        for t in out:
            counts[_primary_artist_key(t.get("artist", ""))] += 1

        try:
            # Pull more *diverse* material from related artists until we fill 20
            rels = sp.artist_related_artists(seed_artist_id).get("artists", []) or []
            for ra in rels[:25]:
                tops = sp.artist_top_tracks(ra.get("id"), country=country).get("tracks", []) or []
                for tt in tops[:10]:
                    tid2 = tt.get("id")
                    if not tid2 or tid2 in have_ids:
                        continue
                    artist_str = ", ".join(a["name"] for a in (tt.get("artists") or []))
                    ak = _primary_artist_key(artist_str)
                    if counts[ak] >= 5:
                        continue

                    vec = analyze_from_youtube(
                        f"{tt.get('name')} {artist_str}",
                        key=cache.key_for_spotify(tid2),
                        title=tt.get("name"),
                        artist=artist_str,
                    )
                    if vec is None:
                        continue
                    sim = cosine_similarity(seed_vec, vec)
                    out.append({
                        "id": tid2,
                        "name": tt.get("name"),
                        "artist": artist_str,
                        "score": float(sim),
                    })
                    have_ids.add(tid2)
                    counts[ak] += 1
                    if len(out) >= top_k:
                        break
                if len(out) >= top_k:
                    break
        except Exception as e:
            print(f"[topup] related-artist top-up failed: {e}")

    # Final strict cut (should be exactly 20 unless the universe truly lacks supply)
    return out[:top_k]
