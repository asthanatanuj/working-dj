"""
track_store.py — Enriched track storage
Holds tracks + audio features in memory. Acts as the DJ's "crates".
"""

import json
import os
from typing import Optional
from spotify_client import SpotifyClient


class TrackStore:
    """
    In-memory store of tracks with audio features.
    Organized into named crates (genre/vibe buckets).
    """

    def __init__(self, client: SpotifyClient):
        self.client = client
        self.crates: dict[str, list[dict]] = {}   # crate_name → enriched tracks
        self.features_cache: dict[str, dict] = {}  # track_id → audio features
        self.cache_file = ".track_cache.json"
        self._load_cache()

    # ─── Cache ────────────────────────────────────────────────────────────────

    def _load_cache(self):
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file) as f:
                    data = json.load(f)
                    self.features_cache = data.get("features", {})
            except Exception:
                pass

    def _save_cache(self):
        try:
            with open(self.cache_file, "w") as f:
                json.dump({"features": self.features_cache}, f)
        except Exception:
            pass

    # ─── Crate management ─────────────────────────────────────────────────────

    def load_playlist_as_crate(self, playlist_id: str, crate_name: str) -> list[dict]:
        """
        Load all tracks from a playlist, enrich with audio features,
        and store as a named crate.
        """
        print(f"🎵 Loading crate '{crate_name}' from playlist {playlist_id}...")
        tracks = self.client.get_playlist_tracks(playlist_id)
        enriched = self._enrich_tracks(tracks)
        self.crates[crate_name] = enriched
        print(f"   ✓ {len(enriched)} tracks loaded")
        return enriched

    def add_tracks_to_crate(self, crate_name: str, tracks: list[dict]):
        """Add pre-fetched tracks to a crate (after enrichment)."""
        enriched = self._enrich_tracks(tracks)
        existing = self.crates.get(crate_name, [])
        existing_ids = {t["id"] for t in existing}
        new_tracks = [t for t in enriched if t["id"] not in existing_ids]
        self.crates[crate_name] = existing + new_tracks

    def get_crate(self, crate_name: str) -> list[dict]:
        return self.crates.get(crate_name, [])

    def get_all_tracks(self) -> list[dict]:
        """Return all tracks across all crates (deduplicated)."""
        seen = set()
        result = []
        for tracks in self.crates.values():
            for t in tracks:
                if t["id"] not in seen:
                    seen.add(t["id"])
                    result.append(t)
        return result

    def list_crates(self) -> list[str]:
        return list(self.crates.keys())

    # ─── Enrichment ───────────────────────────────────────────────────────────

    def _enrich_tracks(self, tracks: list[dict]) -> list[dict]:
        """Fetch audio features and merge into track dicts."""
        ids_to_fetch = [t["id"] for t in tracks if t["id"] not in self.features_cache]
        if ids_to_fetch:
            features = self.client.get_audio_features(ids_to_fetch)
            self.features_cache.update(features)
            self._save_cache()

        enriched = []
        for track in tracks:
            t = dict(track)
            f = self.features_cache.get(track["id"], {})
            t.update({
                "tempo": f.get("tempo", 120.0),
                "energy": f.get("energy", 0.5),
                "valence": f.get("valence", 0.5),
                "danceability": f.get("danceability", 0.5),
                "acousticness": f.get("acousticness", 0.5),
                "instrumentalness": f.get("instrumentalness", 0.0),
                "loudness": f.get("loudness", -10.0),
                "speechiness": f.get("speechiness", 0.1),
                "key": f.get("key", 0),
                "mode": f.get("mode", 1),
                "features_loaded": bool(f),
            })
            enriched.append(t)
        return enriched

    def enrich_track(self, track: dict) -> dict:
        """Enrich a single track with audio features."""
        return self._enrich_tracks([track])[0]

    # ─── Filtering ────────────────────────────────────────────────────────────

    def filter_by_energy(
        self, tracks: list[dict], min_energy: float, max_energy: float
    ) -> list[dict]:
        return [t for t in tracks if min_energy <= t.get("energy", 0.5) <= max_energy]

    def filter_by_tempo(
        self, tracks: list[dict], min_bpm: float, max_bpm: float
    ) -> list[dict]:
        return [t for t in tracks if min_bpm <= t.get("tempo", 120) <= max_bpm]

    def filter_by_crate(self, crate_names: list[str]) -> list[dict]:
        tracks = []
        seen = set()
        for name in crate_names:
            for t in self.crates.get(name, []):
                if t["id"] not in seen:
                    seen.add(t["id"])
                    tracks.append(t)
        return tracks