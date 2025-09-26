# backend/api_main.py

# --- stdlib
import os
import re
import time
import traceback
from typing import List, Dict, Optional

# --- third-party
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel
import spotipy
from dotenv import load_dotenv

# --- our services
from services.spotify_clients import (
    get_spotify_app_client,
    get_spotify_oauth,
    build_spotify_from_session,
)
from services.playlist import create_playlist_with_client
from services.reccomendation import recommend_from_track_id, TRACK_ID_RE


# ------------------------------------------------------------------------------
# App setup
# ------------------------------------------------------------------------------

load_dotenv()

app = FastAPI(title="Music Recommender API")

# Sessions (stable secret in dev; generate fallback if missing)
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
if not SESSION_SECRET:
    import secrets
    SESSION_SECRET = secrets.token_hex(32)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",      # good default for OAuth
    https_only=False,     # set True when serving behind HTTPS / reverse proxy
    max_age=60 * 60 * 24 * 7,
)

# CORS (allow your local/LAN frontends)
DEFAULT_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]
EXTRA_ORIGINS = [o.strip() for o in os.getenv("FRONTEND_ORIGINS", "").split(",") if o.strip()]
ALLOW_ORIGINS = DEFAULT_ORIGINS + EXTRA_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Debug print to confirm redirect URI
print("REDIRECT_URI =", os.getenv("SPOTIPY_REDIRECT_URI"))


# ------------------------------------------------------------------------------
# Models
# ------------------------------------------------------------------------------

class RecommendRequest(BaseModel):
    seed: str                      # Spotify track ID (22 chars)
    top: int = 20
    create_playlist: bool = False
    playlist_name: Optional[str] = None

class TrackOut(BaseModel):
    id: str
    name: str
    artist: str
    score: float

class RecommendResponse(BaseModel):
    seed: str
    top: int
    results: List[TrackOut]
    playlist_url: Optional[str] = None


# ------------------------------------------------------------------------------
# Health
# ------------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok"}


# ------------------------------------------------------------------------------
# Auth / OAuth
# ------------------------------------------------------------------------------

@app.get("/login")
def login(request: Request, force: bool = False):
    """
    Start Spotify OAuth. If force=1, show the account chooser.
    """
    oauth = get_spotify_oauth()
    # Spotipy reads this flag when building the URL
    oauth.show_dialog = bool(force)
    auth_url = oauth.get_authorize_url()
    request.session["oauth_state"] = oauth.state
    return RedirectResponse(auth_url, status_code=302)


@app.post("/switch-account")
def switch_account(request: Request):
    """
    Clear session and force account chooser next time.
    """
    request.session.clear()
    return RedirectResponse("/login?force=1", status_code=302)


@app.get("/callback")
def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """
    OAuth redirect handler: exchange code -> token, stash in session, sanity-call /me.
    """
    if error:
        return {"ok": False, "step": "spotify_auth", "error": error}

    oauth = get_spotify_oauth()

    saved_state = request.session.get("oauth_state")
    if saved_state and state and saved_state != state:
        return {
            "ok": False,
            "step": "state_check",
            "error": "state_mismatch",
            "saved_state": saved_state,
            "got": state,
        }

    try:
        token_info = oauth.get_access_token(code)
    except Exception as e:
        return {"ok": False, "step": "token_exchange", "error": str(e)}

    request.session["spotify_token"] = token_info

    try:
        sp_user = spotipy.Spotify(auth=token_info["access_token"])
        me = sp_user.me()
    except Exception as e:
        return {"ok": False, "step": "me_fetch", "error": str(e)}

    return {
        "ok": True,
        "user": {"id": me["id"], "display_name": me.get("display_name")},
        "expires_at": token_info.get("expires_at"),
        "scope": token_info.get("scope"),
    }


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/me")
def me(request: Request):
    """
    Return whether a user token is present/valid.
    """
    token = request.session.get("spotify_token")
    if not token:
        return {"connected": False}
    try:
        sp_user = spotipy.Spotify(auth=token["access_token"])
        user = sp_user.me()
        return {"connected": True, "id": user["id"], "name": user.get("display_name")}
    except Exception:
        return {"connected": False}


# ------------------------------------------------------------------------------
# Search for dropdown
# ------------------------------------------------------------------------------

@app.get("/search/tracks")
def search_tracks(q: str = Query(..., min_length=1), limit: int = 10, market: str = "GB") -> List[Dict]:
    """
    App-client search used by the frontend autocomplete. Returns compact track dicts.
    """
    sp = get_spotify_app_client()
    res = sp.search(q=q.strip(), type="track", limit=min(limit, 20), market=market)
    items = res.get("tracks", {}).get("items", []) or []

    out: List[Dict] = []
    for t in items:
        album = t.get("album") or {}
        images = album.get("images") or []
        img = images[-1]["url"] if images else None  # smallest if present
        out.append({
            "id": t.get("id"),
            "name": t.get("name"),
            "artists": ", ".join(a["name"] for a in (t.get("artists") or [])),
            "album": album.get("name"),
            "image": img,
            "uri": t.get("uri"),
        })
    return out


# ------------------------------------------------------------------------------
# Recommend (track-ID only)
# ------------------------------------------------------------------------------

@app.post("/recommend", response_model=RecommendResponse)
def recommend(req: RecommendRequest, request: Request):
    try:
        sp_app = get_spotify_app_client()

        seed_raw = (req.seed or "").strip()
        print(f"[debug] /recommend seed_in={seed_raw!r}")

        if not TRACK_ID_RE.fullmatch(seed_raw):
            raise HTTPException(
                status_code=422,
                detail="Expecting a Spotify track ID (22 chars). Pick a track from the dropdown."
            )

        desired_top = 20  # <-- force 20 results
        raw = recommend_from_track_id(sp_app, seed_raw, top_k=desired_top, country="GB")

        results: List[Dict] = []
        for i, t in enumerate(raw):
            try:
                if isinstance(t, dict):
                    rid = t.get("id"); nm = t.get("name"); art = t.get("artist"); sc = float(t.get("score", 0.0))
                else:
                    rid, nm, art, sc = t
                results.append({"id": str(rid), "name": str(nm), "artist": str(art), "score": float(sc)})
            except Exception as e:
                print(f"[normalize] skipped index {i}: {e!r}")

        if not results:
            raise RuntimeError("No valid results to return after normalization.")

        playlist_url = None
        if req.create_playlist:
            sp_user = build_spotify_from_session(request)
            meta = create_playlist_with_client(
                sp_user,
                results,
                name=req.playlist_name or "PYTHON MADE",
                public=True,
            )
            playlist_url = meta["url"]

        return {
            "seed": req.seed,
            "top": desired_top,  # <-- reflect 20 in the response
            "results": results,
            "playlist_url": playlist_url,
        }

    except HTTPException:
        raise
    except RuntimeError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=str(e))
