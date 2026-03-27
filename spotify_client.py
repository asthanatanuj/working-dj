"""
spotify_client.py — Core Spotify API utility layer
All raw API interaction lives here. Everything else calls this.
"""

import time
from typing import Optional
import spotipy


class SpotifyClient:
    def __init__(self, sp: spotipy.Spotify):
        self.sp = sp
        self._user_id: Optional[str] = None

    @property
    def user_id(self) -> str:
        if not self._user_id:
            self._user_id = self.sp.current_user()["id"]
        return self._user_id

    # ─── Playlists ────────────────────────────────────────────────────────────

    def get_all_playlists(self) -> list[dict]:
        """Fetch all playlists for the current user."""
        playlists = []
        results = self.sp.current_user_playlists(limit=50)
        while results:
            for item in results["items"]:
                if item:
                    playlists.append({
                        "id": item["id"],
                        "name": item["name"],
                        "track_count": (item.get("tracks") or item.get("items") or {}).get("total", 0),                        "owner": item["owner"]["display_name"],
                        "public": item.get("public", False),
                    })
            results = self.sp.next(results) if results.get("next") else None
        return playlists

    def get_playlist_tracks(self, playlist_id: str) -> list[dict]:
        """Fetch all tracks from a playlist with full metadata."""
        tracks = []
        results = self.sp.playlist_items(playlist_id, limit=100)
        while results:
            for item in results["items"]:
                if not item:
                    continue
                track = item.get("track") or item.get("item")
                if not track:
                    continue
                if track.get("id"):
                    tracks.append(self._format_track(track))
            results = self.sp.next(results) if results.get("next") else None
        return tracks

    def create_playlist(self, name: str, description: str = "", public: bool = False) -> dict:
        """Create a new playlist and return its data."""
        result = self.sp.user_playlist_create(
            user=self.user_id,
            name=name,
            public=public,
            description=description,
        )
        return {"id": result["id"], "name": result["name"], "uri": result["uri"]}

    def add_tracks_to_playlist(self, playlist_id: str, track_uris: list[str]) -> bool:
        """Add tracks to a playlist in batches of 100."""
        for i in range(0, len(track_uris), 100):
            batch = track_uris[i:i + 100]
            self.sp.playlist_add_items(playlist_id, batch)
        return True

    def replace_playlist_tracks(self, playlist_id: str, track_uris: list[str]) -> bool:
        """Replace all tracks in a playlist."""
        self.sp.playlist_replace_items(playlist_id, [])
        if track_uris:
            self.add_tracks_to_playlist(playlist_id, track_uris)
        return True

    # ─── Search ───────────────────────────────────────────────────────────────

    def search_tracks(self, query: str, limit: int = 20) -> list[dict]:
        """Search for tracks by query string."""
        results = self.sp.search(q=query, type="track", limit=limit)
        tracks = []
        for track in results["tracks"]["items"]:
            if track and track.get("id"):
                tracks.append(self._format_track(track))
        return tracks

    def search_by_genre(self, genre: str, limit: int = 50) -> list[dict]:
        """Search tracks by genre using Spotify's genre seeds."""
        results = self.sp.search(q=f"genre:{genre}", type="track", limit=limit)
        tracks = []
        for track in results["tracks"]["items"]:
            if track and track.get("id"):
                tracks.append(self._format_track(track))
        return tracks

    # ─── Audio Features ───────────────────────────────────────────────────────

    def get_audio_features(self, track_ids: list[str]) -> dict[str, dict]:
        """
        Fetch audio features for multiple tracks.
        Returns dict keyed by track_id.
        """
        features_map = {}
        for i in range(0, len(track_ids), 100):
            batch = track_ids[i:i + 100]
            results = self.sp.audio_features(batch)
            if results:
                for f in results:
                    if f:
                        features_map[f["id"]] = {
                            "tempo": f.get("tempo", 120),
                            "energy": f.get("energy", 0.5),
                            "valence": f.get("valence", 0.5),
                            "danceability": f.get("danceability", 0.5),
                            "acousticness": f.get("acousticness", 0.5),
                            "instrumentalness": f.get("instrumentalness", 0.0),
                            "loudness": f.get("loudness", -10),
                            "speechiness": f.get("speechiness", 0.1),
                            "key": f.get("key", 0),
                            "mode": f.get("mode", 1),
                            "time_signature": f.get("time_signature", 4),
                            "duration_ms": f.get("duration_ms", 0),
                        }
        return features_map

    # ─── Recommendations ──────────────────────────────────────────────────────

    def get_recommendations(
        self,
        seed_tracks: list[str] = None,
        seed_genres: list[str] = None,
        seed_artists: list[str] = None,
        target_energy: float = None,
        target_tempo: float = None,
        target_valence: float = None,
        limit: int = 20,
    ) -> list[dict]:
        """Get track recommendations from Spotify."""
        kwargs = {"limit": limit}
        if seed_tracks:
            kwargs["seed_tracks"] = seed_tracks[:5]
        if seed_genres:
            kwargs["seed_genres"] = seed_genres[:5]
        if seed_artists:
            kwargs["seed_artists"] = seed_artists[:5]
        if target_energy is not None:
            kwargs["target_energy"] = target_energy
        if target_tempo is not None:
            kwargs["target_tempo"] = target_tempo
        if target_valence is not None:
            kwargs["target_valence"] = target_valence

        results = self.sp.recommendations(**kwargs)
        return [self._format_track(t) for t in results["tracks"] if t and t.get("id")]

    # ─── Playback ─────────────────────────────────────────────────────────────

    def get_playback_state(self) -> Optional[dict]:
        """Return current playback state or None."""
        return self.sp.current_playback()

    def play_playlist(self, playlist_uri: str, device_id: str = None) -> bool:
        """Start playing a playlist from the beginning."""
        kwargs = {"context_uri": playlist_uri}
        if device_id:
            kwargs["device_id"] = device_id
        self.sp.start_playback(**kwargs)
        return True

    def play_tracks(self, track_uris: list[str], device_id: str = None) -> bool:
        """Play a list of tracks directly."""
        kwargs = {"uris": track_uris}
        if device_id:
            kwargs["device_id"] = device_id
        self.sp.start_playback(**kwargs)
        return True

    def pause(self, device_id: str = None) -> bool:
        self.sp.pause_playback(device_id=device_id)
        return True

    def resume(self, device_id: str = None) -> bool:
        self.sp.start_playback(device_id=device_id)
        return True

    def skip_next(self, device_id: str = None) -> bool:
        self.sp.next_track(device_id=device_id)
        return True

    def set_volume(self, volume: int, device_id: str = None) -> bool:
        """Set volume 0–100."""
        self.sp.volume(volume, device_id=device_id)
        return True

    def set_crossfade(self, seconds: int) -> bool:
        """Enable crossfade (requires Spotify Premium)."""
        # Crossfade is set in the Spotify client, not via API directly.
        # We surface this as a UI hint only.
        return True

    def get_devices(self) -> list[dict]:
        """Return available Spotify devices."""
        result = self.sp.devices()
        return result.get("devices", [])

    def get_recently_played(self, limit: int = 50) -> list[dict]:
        """Get recently played tracks."""
        results = self.sp.current_user_recently_played(limit=limit)
        tracks = []
        for item in results.get("items", []):
            if item and item.get("track"):
                tracks.append(self._format_track(item["track"]))
        return tracks

    def get_top_tracks(self, time_range: str = "medium_term", limit: int = 50) -> list[dict]:
        """Get user's top tracks."""
        results = self.sp.current_user_top_tracks(time_range=time_range, limit=limit)
        return [self._format_track(t) for t in results["items"] if t and t.get("id")]

    # ─── Helpers ──────────────────────────────────────────────────────────────

    def _format_track(self, track: dict) -> dict:
        """Normalize a raw Spotify track object."""
        artists = track.get("artists", [])
        album = track.get("album", {})
        images = album.get("images", [])
        return {
            "id": track["id"],
            "uri": track["uri"],
            "name": track["name"],
            "artist": artists[0]["name"] if artists else "Unknown",
            "artist_id": artists[0]["id"] if artists else None,
            "all_artists": [a["name"] for a in artists],
            "album": album.get("name", ""),
            "album_id": album.get("id"),
            "duration_ms": track.get("duration_ms", 0),
            "popularity": track.get("popularity", 0),
            "explicit": track.get("explicit", False),
            "preview_url": track.get("preview_url"),
            "image_url": images[0]["url"] if images else None,
            "release_date": album.get("release_date", ""),
        }