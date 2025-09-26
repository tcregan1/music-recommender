import { useEffect, useRef, useState, memo } from "react";
import { getMe, recommend, loginUrl, searchTracks } from "./api";
import LiquidEther from "./components/LiquidEther";



/* ---------------- Spotify connect / status ---------------- */

function ConnectSpotifyButton() {
  const connect = () => window.open(loginUrl(), "_blank", "noopener,noreferrer");
  return <button onClick={connect}>Connect Spotify</button>;
}

function SpotifyStatus() {
  const [me, setMe] = useState({ connected: false });
  const [loading, setLoading] = useState(true);

  const refresh = async () => {
    try {
      const data = await getMe();
      setMe(data);
    } catch {
      setMe({ connected: false });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { refresh(); }, []);
  if (loading) return <p>Checking Spotify status…</p>;

  return me.connected ? (
    <p>
      Connected to Spotify as <strong>{me.name || me.id}</strong>{" "}
      <button onClick={refresh} style={{ marginLeft: 8 }}>Refresh</button>
    </p>
  ) : (
    <div>
      <ConnectSpotifyButton />{" "}
      <button onClick={refresh} style={{ marginLeft: 8 }}>Refresh</button>
    </div>
  );
}

/* ---------------- Track Autocomplete (dark, single-click) ---------------- */

function TrackAutocomplete({ value, onChangeText, onPickTrack }) {
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(-1);
  const [loading, setLoading] = useState(false);
  const timer = useRef(null);
  const listRef = useRef(null);
  const abortRef = useRef(null);

  // NEW: prevent one extra search when we update the input after a selection
  const skipNextSearch = useRef(false);

  const ui = {
    panel: "#0f1720",
    input: "#111827",
    border: "#1f2937",
    text: "#e5e7eb",
    sub: "#94a3b8",
    hover: "rgba(255,255,255,0.08)",
  };

  // Debounced search with cancellation (fast 120ms)
  useEffect(() => {
    // If we just picked a track and updated the input, skip this cycle
    if (skipNextSearch.current) {
      skipNextSearch.current = false;
      return;
    }

    clearTimeout(timer.current);
    if (abortRef.current) { abortRef.current.abort(); abortRef.current = null; }

    const q = (value || "").trim();
    if (q.length < 1) {
      setResults([]); setOpen(false); setLoading(false); setHighlight(-1);
      return;
    }

    setLoading(true);
    setOpen(true);

    timer.current = setTimeout(async () => {
      try {
        const ctrl = new AbortController();
        abortRef.current = ctrl;
        // Make sure your searchTracks supports an optional { signal } arg.
        const r = await searchTracks(q, { signal: ctrl.signal });
        if (!ctrl.signal.aborted) {
          setResults(r || []);
          setHighlight((r && r.length) ? 0 : -1);
        }
      } catch {
        setResults([]); setOpen(false); setHighlight(-1);
      } finally {
        if (!abortRef.current || !abortRef.current.signal.aborted) {
          setLoading(false);
          abortRef.current = null;
        }
      }
    }, 120);

    return () => clearTimeout(timer.current);
  }, [value]);

  const onKeyDown = (e) => {
    if (!open || results.length === 0) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setHighlight(h => Math.min(h + 1, results.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHighlight(h => Math.max(h - 1, 0)); }
    else if (e.key === "Enter" && highlight >= 0) { e.preventDefault(); pick(results[highlight]); }
    else if (e.key === "Escape") { setOpen(false); }
  };

  // SINGLE CLICK: run pick on mousedown so the blur doesn't swallow it
  const pick = (t) => {
    // Stop any in-flight search and close the menu immediately
    if (abortRef.current) { abortRef.current.abort(); abortRef.current = null; }
    setOpen(false); setResults([]); setHighlight(-1);

    // prevent a second search caused by updating the input label
    skipNextSearch.current = true;
    onChangeText(`${t.name} — ${t.artists}`);   // show selection in input
    onPickTrack?.(t);                           // send full track (includes id)
  };

  useEffect(() => {
    if (!listRef.current || highlight < 0) return;
    const el = listRef.current.querySelector(`[data-idx="${highlight}"]`);
    if (el?.scrollIntoView) el.scrollIntoView({ block: "nearest" });
  }, [highlight]);

  return (
    <div style={{ position: "relative", maxWidth: 560 }}>
      <input
        value={value}
        onChange={(e) => onChangeText(e.target.value)}
        onFocus={() => { if (results.length || loading) setOpen(true); }}
        onKeyDown={onKeyDown}
        placeholder='Type a song (e.g., "Fly Away")'
        style={{
          width: "100%", padding: "10px 12px", borderRadius: 8,
          border: `1px solid ${ui.border}`, background: ui.input, color: ui.text, outline: "none",
        }}
        aria-autocomplete="list"
        aria-expanded={open}
      />

      {(open || loading) && (
        <div
          ref={listRef}
          style={{
            position: "absolute", top: "110%", left: 0, right: 0, zIndex: 20,
            background: ui.panel, border: `1px solid ${ui.border}`, borderRadius: 8,
            boxShadow: "0 8px 24px rgba(0,0,0,0.5)", overflowY: "auto", maxHeight: 320, color: ui.text,
          }}
          role="listbox"
        >
          {loading && <div style={{ padding: 10, color: ui.sub, fontSize: 13 }}>Searching…</div>}

          {!loading && results.map((t, idx) => (
            <button
              key={t.id}
              data-idx={idx}
              onMouseDown={(e) => { e.preventDefault(); pick(t); }} // ONE CLICK
              style={{
                display: "flex", alignItems: "center", gap: 10, width: "100%",
                padding: 10, cursor: "pointer", border: "none",
                background: idx === highlight ? ui.hover : "transparent",
                textAlign: "left", color: ui.text,
              }}
              role="option"
              aria-selected={idx === highlight}
            >
              {t.image
                ? <img src={t.image} alt="" width={40} height={40} style={{ borderRadius: 6, objectFit: "cover" }} />
                : <div style={{ width: 40, height: 40, borderRadius: 6, background: ui.border }} />
              }
              <div style={{ lineHeight: 1.2 }}>
                <div style={{ fontWeight: 600 }}>{t.name}</div>
                <div style={{ fontSize: 12, color: ui.sub }}>
                  {t.artists}{t.album ? ` • ${t.album}` : ""}
                </div>
              </div>
            </button>
          ))}

          {!loading && results.length === 0 && (
            <div style={{ padding: 10, color: ui.sub, fontSize: 13 }}>No results</div>
          )}
        </div>
      )}
    </div>
  );
}

/* ---------------- Main App ---------------- */

const Background = memo(function Background() {
  return (
    <div
      aria-hidden
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 0,
        pointerEvents: "none",
        // these two hints keep it smooth
        willChange: "transform, opacity",
        contain: "strict",
      }}
    >
      <LiquidEther />
    </div>
  );
});

export default function App() {
  const [recs, setRecs] = useState([]);
  const [seedText, setSeedText] = useState("");
  const [error, setError] = useState(null);
  const [createPlaylist, setCreatePlaylist] = useState(false);
  const [playlistName, setPlaylistName] = useState("");
  const [playlistUrl, setPlaylistUrl] = useState(null);
  const [loading, setLoading] = useState(false);

  // store the picked track ID until the user clicks "Generate results"
  const pickedTrackIdRef = useRef(null);

  const runRecs = async (seedValue) => {
    setError(null); setRecs([]); setPlaylistUrl(null); setLoading(true);
    try {
      const data = await recommend({
        seed: seedValue,                           // <- uses ID of selected item
        top: 20,
        create_playlist: createPlaylist,
        playlist_name: playlistName || null,
      });
      setRecs(data.results || []);
      setPlaylistUrl(data.playlist_url || null);
    } catch (e) {
      setError(e.message || String(e));
    } finally {
      setLoading(false);
    }
  };

  // Selecting an item now ONLY saves the ID + shows its label
  const handlePickTrack = (t) => {
    pickedTrackIdRef.current = t.id;              // save ID
    setSeedText(`${t.name} — ${t.artists}`);      // show label
    // No auto run here — wait for the button click
  };

  // If the user types instead of clicking, clear the picked ID
  const handleChangeText = (v) => {
    setSeedText(v);
    pickedTrackIdRef.current = null;
  };

  const canGenerate = !!pickedTrackIdRef.current && !loading;

return (
  <>
    <Background />

    {/* Page wrapper using .container (now that App.css is loaded) */}
    <div
      className="container"
      style={{
        minHeight: "100vh",
        color: "#e5e7eb",
        position: "relative",
        zIndex: 1,
        display: "grid",
        placeItems: "center",     // center the inner column both ways
      }}
    >
      {/* Centered column so content isn't hugging the left */}
      <div style={{ width: "min(720px, 92vw)", textAlign: "center" }}>
        <h1>Music Recommender</h1>

        <SpotifyStatus />

        <div style={{ marginTop: 16 }}>
          <label style={{ display: "block", marginBottom: 6 }}>
            <strong>Pick a seed track</strong>
          </label>

          <TrackAutocomplete
            value={seedText}
            onChangeText={handleChangeText}
            onPickTrack={handlePickTrack}
          />

          <div style={{ marginTop: 8, fontSize: 13, color: "#cbd5e1" }}>
            Using: {pickedTrackIdRef.current
              ? <span>Track ID <code>{pickedTrackIdRef.current}</code> ({seedText})</span>
              : <span>Type to search, then click a result</span>}
          </div>

          <div style={{ marginTop: 10 }}>
            <button
              onClick={() => runRecs(pickedTrackIdRef.current)}
              disabled={!canGenerate}
              style={{
                padding: "8px 12px",
                borderRadius: 8,
                border: "1px solid #1f2937",
                background: canGenerate ? "#1f2937" : "#0f1720",
                color: "#e5e7eb",
                cursor: canGenerate ? "pointer" : "not-allowed",
              }}
              aria-disabled={!canGenerate}
              title={!pickedTrackIdRef.current ? "Pick a track first" : undefined}
            >
              Generate results
            </button>
          </div>
        </div>

        <div style={{ marginTop: 16 }}>
          <label>
            <input
              type="checkbox"
              checked={createPlaylist}
              onChange={(e) => setCreatePlaylist(e.target.checked)}
              style={{ marginRight: 6 }}
            />
            Create Spotify playlist
          </label>

          {createPlaylist && (
            <input
              type="text"
              placeholder="Playlist name (optional)"
              value={playlistName}
              onChange={(e) => setPlaylistName(e.target.value)}
              style={{ marginLeft: 10 }}
            />
          )}
        </div>

        {playlistUrl && (
          <p style={{ marginTop: 8 }}>
            Playlist created:{" "}
            <a href={playlistUrl} target="_blank" rel="noreferrer">
              Open in Spotify
            </a>
          </p>
        )}

        {error && (
          <p style={{ color: "#fca5a5", marginTop: 8 }}>
            Error: {error}
            {String(error).includes("401") && (
              <> — You might need to <a href={loginUrl()} target="_blank" rel="noreferrer" style={{ color: "#93c5fd" }}>connect Spotify</a> first.</>
            )}
          </p>
        )}

        <div style={{ marginTop: 16, textAlign: "left" }}>
          <h3 style={{ marginBottom: 6, textAlign: "center" }}>Results</h3>
          {loading && <p>Scoring candidates…</p>}
          {!loading && recs.length === 0 && <p>No results yet.</p>}
          {!loading && recs.length > 0 && (
            <ul style={{ paddingLeft: 18 }}>
              {recs.map((r) => (
                <li key={r.id}>
                  {r.name} — {r.artist}{" "}
                  <span style={{ color: "#94a3b8" }}>({Number(r.score).toFixed(3)})</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  </>
);





}
