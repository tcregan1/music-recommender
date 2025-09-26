
from __future__ import annotations

from typing import List, Dict, Optional
import spotipy


def create_playlist_with_client(sp_user: spotipy.Spotify, top_scored, name: str,
                                public: bool = True,
                                description: str = "This playlist was made using this app"):
    me = sp_user.me()
    playlist = sp_user.user_playlist_create(user=me["id"], name=name, public=public, description=description)

    seen = set()
    track_ids = []
    for item in top_scored:
        tid = item.get("id") if isinstance(item, dict) else (item[0] if item else None)
        if tid and tid not in seen:
            seen.add(tid)
            track_ids.append(tid)

    for i in range(0, len(track_ids), 100):
        sp_user.playlist_add_items(playlist_id=playlist["id"], items=track_ids[i:i + 100])

    url = playlist["external_urls"]["spotify"]
    return {"id": playlist["id"], "url": url, "count": len(track_ids), "name": name, "public": public}
