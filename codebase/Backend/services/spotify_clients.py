import os
import time

import spotipy
from spotipy.oauth2 import SpotifyOAuth, SpotifyClientCredentials

from dotenv import load_dotenv
from fastapi import HTTPException, Request

# Load env vars from backend/.env once
load_dotenv()

def get_spotify_app_client():
    return spotipy.Spotify(
        auth_manager=SpotifyClientCredentials(
            client_id=os.getenv("SPOTIPY_CLIENT_ID"),
            client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
        ),
        requests_timeout=30,
        retries=5,
        status_forcelist=(429, 500, 502, 503, 504),
        backoff_factor=0.5,
    )
    
def get_spotify_oauth():
    return SpotifyOAuth(
        client_id=os.getenv("SPOTIPY_CLIENT_ID"),
        client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
        redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI"),
        scope="playlist-modify-public playlist-modify-private",
        open_browser=False,
        cache_path=None,
        show_dialog=False,
    )
    

def build_spotify_from_session(request: Request) -> spotipy.Spotify:
    token = request.session.get("spotify_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not logged in to Spotify. Visit /login first.")

    try:
        expires_at = float(token.get("expires_at", 0))
    except Exception:
        expires_at = 0.0

    if expires_at - time.time() < 60:
        oauth = get_spotify_oauth()
        token = oauth.refresh_access_token(token["refresh_token"])
        request.session["spotify_token"] = token

    return spotipy.Spotify(
        auth=token["access_token"],
        requests_timeout=30,
        retries=5,
        status_forcelist=(429, 500, 502, 503, 504),
        backoff_factor=0.5,
    )