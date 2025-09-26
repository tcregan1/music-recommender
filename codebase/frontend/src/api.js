// api.js
const BASE = "http://127.0.0.1:8001"; // fine while testing; you can switch to "/api" via Vite proxy later

export function loginUrl() {
  return `${BASE}/login`;
}

export async function getMe() {
  const res = await fetch(`${BASE}/me`, { credentials: "include" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// Allow an AbortController signal; start after 1 char for quicker suggestions
export async function searchTracks(q, opts = {}) {
  if (!q || q.trim().length < 1) return [];
  const res = await fetch(
    `${BASE}/search/tracks?q=${encodeURIComponent(q)}&limit=10`,
    {
      credentials: "include",       // harmless here
      signal: opts.signal ?? null,  // ← supports cancellation
    }
  );
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// Small helper to validate a Spotify track ID
function isTrackId(s) {
  return typeof s === "string" && /^[0-9A-Za-z]{22}$/.test(s.trim());
}

export async function recommend({ seed, top = 20, create_playlist = false, playlist_name = null }) {
  // Client-side guard so you don’t hit a 422 with a vague message
  if (!isTrackId(seed)) {
    throw new Error("Pick a track from the dropdown first (need a Spotify track ID).");
  }

  const res = await fetch(`${BASE}/recommend`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ seed, top, create_playlist, playlist_name }),
  });

  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const e = await res.json();
      if (e?.detail) msg += ` — ${e.detail}`;
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}
