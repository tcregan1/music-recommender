# services/features.py

from __future__ import annotations

import numpy as np
from typing import Optional

# Essentia (feature extraction)
try:
    import essentia
    import essentia.standard as es
except Exception as e:
    raise ImportError(
        "Essentia is required for audio feature extraction. "
        "Install with `pip install essentia` (or the correct wheel for your OS)."
    ) from e

# Your local helpers (expected in backend/ alongside services/)
from audio_segment import ensure_audio, ensure_clip   # downloads/cuts the audio
import local_cache as cache                           # simple disk cache for vectors


# Reuse one extractor instance (faster)
_EXTRACTOR = es.MusicExtractor(
    lowlevelStats=['mean', 'stdev'],
    rhythmStats=['mean'],
    tonalStats=['mean'],
)


def analyze_from_youtube(
    title_and_artist: str,
    *,
    key: Optional[str] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> Optional[np.ndarray]:
    """
    Return a feature vector (np.ndarray) for a song, using a short audio clip.
    Caches results (via local_cache) so repeat calls are instant.

    Priority for cache key:
      1) explicit `key` arg (e.g., cache.key_for_spotify(track_id))
      2) cache.key_for_query(title, artist) if both provided
      3) cache.key_for_query(title_and_artist, "")
    """
    # Build cache key
    if key:
        cache_key = key
    elif title is not None and artist is not None:
        cache_key = cache.key_for_query(str(title), str(artist))
    else:
        cache_key = cache.key_for_query(str(title_and_artist), "")

    # Try cache first
    try:
        if cache.exists(cache_key):
            vec, _meta = cache.load(cache_key)
            print("✅ Cached vector hit")
            return np.asarray(vec, dtype=float)
    except Exception:
        # if cache is corrupt or missing, continue to rebuild
        pass

    # Ensure we have audio → clip on disk (your helpers handle downloading and trimming)
    try:
        print(f"🔎 Fetching audio for: {title_and_artist}")
        audio_path = ensure_audio(title_and_artist, cache_key)

        print("✂️  Making clip…")
        clip_path = ensure_clip(audio_path, cache_key)
    except Exception as e:
        print(f"[features] audio pipeline failed: {e}")
        return None

    # Extract features with Essentia
    try:
        features, _ = _EXTRACTOR(str(clip_path))
    except Exception as e:
        print(f"[features] Essentia extractor failed: {e}")
        return None

    # Build numeric vector
    vec = build_feature_vector(features)

    # Save to cache with a tiny metadata blob (helps with debugging)
    try:
        p = cache.paths_for_key(cache_key)
        cache.save(
            cache_key,
            vec,
            {
                "title": title or title_and_artist,
                "artist": artist or "",
                "clip": str(p.get("clip", "")),
                "audio": str(p.get("audio", "")),
                "dims": int(vec.shape[0]),
            },
        )
        print("💾 Cached vector saved")
    except Exception as e:
        print(f"[features] cache save failed: {e}")

    return vec


def build_feature_vector(features) -> np.ndarray:
    """
    Reduce Essentia’s feature dict into a fixed-length numeric vector.
    You can tweak which descriptors you include here.
    """
    names = set(features.descriptorNames())

    vec: list[float] = []

    # MFCC (13 dims)
    if 'lowlevel.mfcc.mean' in names:
        vec.extend([float(x) for x in features['lowlevel.mfcc.mean']])
    else:
        vec.extend([0.0] * 13)

    # Spectral centroid / flux
    vec.append(float(features['lowlevel.spectral_centroid.mean']) if 'lowlevel.spectral_centroid.mean' in names else 0.0)
    vec.append(float(features['lowlevel.spectral_flux.mean']) if 'lowlevel.spectral_flux.mean' in names else 0.0)

    # Tempo
    vec.append(float(features['rhythm.bpm']) if 'rhythm.bpm' in names else 0.0)

    # Harmonic pitch class profile (12 dims)
    if 'tonal.hpcp.mean' in names:
        vec.extend([float(x) for x in features['tonal.hpcp.mean']])
    else:
        vec.extend([0.0] * 12)

    # Onset rate (name can differ depending on pipeline)
    if 'rhythm.onset_rate.mean' in names:
        vec.append(float(features['rhythm.onset_rate.mean']))
    elif 'rhythm.onset_rate' in names:
        vec.append(float(features['rhythm.onset_rate']))
    else:
        vec.append(0.0)

    return np.asarray(vec, dtype=float)


def cosine_similarity(vec1, vec2) -> float:
    """
    Cosine similarity in [0,1] for non-negative vectors (or [-1,1] if signed).
    Returns 0.0 if either vector is all zeros.
    """
    v1 = np.asarray(vec1, dtype=float)
    v2 = np.asarray(vec2, dtype=float)

    n1 = np.linalg.norm(v1)
    n2 = np.linalg.norm(v2)
    if n1 == 0.0 or n2 == 0.0:
        return 0.0

    return float(np.dot(v1, v2) / (n1 * n2))
