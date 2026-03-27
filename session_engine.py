"""
session_engine.py — The AI DJ Decision Engine
This is the heart of the system. It handles:
  - Track ordering and transition logic
  - Energy arc management
  - Artist spacing
  - Genre balance
  - User behavior adaptation (skips, likes)
  - Queue management

Philosophy: This is a DJ, not a recommender.
Ordering and transitions matter more than similarity.
"""

import random
import math
from dataclasses import dataclass, field
from typing import Optional
from track_store import TrackStore


# ─── Constants ────────────────────────────────────────────────────────────────

# Harmonic mixing key compatibility (Camelot wheel)
CAMELOT = {
    0: "8B", 1: "3B", 2: "10B", 3: "5B", 4: "12B", 5: "7B",
    6: "2B", 7: "9B", 8: "4B", 9: "11B", 10: "6B", 11: "1B",
}
CAMELOT_MINOR = {
    0: "5A", 1: "12A", 2: "7A", 3: "2A", 4: "9A", 5: "4A",
    6: "11A", 7: "6A", 8: "1A", 9: "8A", 10: "3A", 11: "10A",
}

COMPATIBLE_CAMELOT = {
    # Same key, relative major/minor, +1/-1 neighbor
    "1A": ["1A", "1B", "2A", "12A"],
    "2A": ["2A", "2B", "3A", "1A"],
    "3A": ["3A", "3B", "4A", "2A"],
    "4A": ["4A", "4B", "5A", "3A"],
    "5A": ["5A", "5B", "6A", "4A"],
    "6A": ["6A", "6B", "7A", "5A"],
    "7A": ["7A", "7B", "8A", "6A"],
    "8A": ["8A", "8B", "9A", "7A"],
    "9A": ["9A", "9B", "10A", "8A"],
    "10A": ["10A", "10B", "11A", "9A"],
    "11A": ["11A", "11B", "12A", "10A"],
    "12A": ["12A", "12B", "1A", "11A"],
    "1B": ["1B", "1A", "2B", "12B"],
    "2B": ["2B", "2A", "3B", "1B"],
    "3B": ["3B", "3A", "4B", "2B"],
    "4B": ["4B", "4A", "5B", "3B"],
    "5B": ["5B", "5A", "6B", "4B"],
    "6B": ["6B", "6A", "7B", "5B"],
    "7B": ["7B", "7A", "8B", "6B"],
    "8B": ["8B", "8A", "9B", "7B"],
    "9B": ["9B", "9A", "10B", "8B"],
    "10B": ["10B", "10A", "11B", "9B"],
    "11B": ["11B", "11A", "12B", "10B"],
    "12B": ["12B", "12A", "1B", "11B"],
}


def get_camelot_key(key: int, mode: int) -> str:
    if mode == 1:
        return CAMELOT.get(key, "?")
    else:
        return CAMELOT_MINOR.get(key, "?")


def keys_compatible(key1: str, key2: str) -> bool:
    compatible = COMPATIBLE_CAMELOT.get(key1, [key1])
    return key2 in compatible


# ─── Data structures ──────────────────────────────────────────────────────────

@dataclass
class SessionConfig:
    """User-configurable session parameters."""
    target_energy: float = 0.65          # 0.0–1.0
    energy_direction: str = "build"      # "build", "drop", "steady", "wave"
    allowed_crates: list = field(default_factory=list)
    min_tempo: float = 80.0
    max_tempo: float = 180.0
    artist_cooldown: int = 4             # min tracks before same artist repeats
    max_playlist_size: int = 30
    enable_harmonic_mixing: bool = True
    transition_strictness: float = 0.7  # 0=loose, 1=strict
    avoid_explicit: bool = False


@dataclass
class TrackEvent:
    """Records what happened with a track."""
    track_id: str
    position: int
    action: str   # "played", "skipped", "liked", "disliked"
    skip_at_pct: Optional[float] = None  # 0–1, how far through when skipped


# ─── Engine ───────────────────────────────────────────────────────────────────

class SessionEngine:
    """
    The AI DJ.
    Builds ordered playlists, handles transitions, adapts to user behavior.
    """

    def __init__(self, store: TrackStore, config: SessionConfig = None):
        self.store = store
        self.config = config or SessionConfig()

        # Session state
        self.queue: list[dict] = []           # ordered tracks for this session
        self.played_ids: list[str] = []       # track IDs played so far
        self.history: list[TrackEvent] = []   # full event log
        self.current_index: int = 0
        self.session_number: int = 0

        # Adaptive weights (start neutral, updated from behavior)
        self.artist_weights: dict[str, float] = {}   # artist_id → preference
        self.track_scores: dict[str, float] = {}     # track_id → preference
        self.skipped_ids: set[str] = set()
        self.liked_ids: set[str] = set()

    # ─── Session management ───────────────────────────────────────────────────

    def start_new_session(self, seed_tracks: list[dict] = None) -> list[dict]:
        """
        Build a fresh ordered playlist for this session.
        Returns the ordered queue.
        """
        self.session_number += 1
        self.queue = []
        self.current_index = 0

        # Pull candidate pool from allowed crates
        if self.config.allowed_crates:
            candidates = self.store.filter_by_crate(self.config.allowed_crates)
        else:
            candidates = self.store.get_all_tracks()

        if not candidates:
            return []

        # Filter by tempo range
        candidates = self.store.filter_by_tempo(
            candidates, self.config.min_tempo, self.config.max_tempo
        )

        # Filter explicit if needed
        if self.config.avoid_explicit:
            candidates = [t for t in candidates if not t.get("explicit", False)]

        # Remove recently skipped (penalty but not ban)
        non_skipped = [t for t in candidates if t["id"] not in self.skipped_ids]
        if len(non_skipped) >= 5:
            candidates = non_skipped

        if not candidates:
            return []

        # Choose starting track
        if seed_tracks:
            start = seed_tracks[0]
        else:
            start = self._pick_start_track(candidates)

        # Build ordered queue via greedy transition scoring
        self.queue = self._build_ordered_queue(start, candidates)
        return self.queue

    def _pick_start_track(self, candidates: list[dict]) -> dict:
        """
        Pick the first track. For a build arc, start mid-energy.
        For a drop arc, start high.
        """
        target = self.config.target_energy
        if self.config.energy_direction == "build":
            target = max(0.3, target - 0.3)
        elif self.config.energy_direction == "drop":
            target = min(1.0, target + 0.2)

        # Score candidates; prefer well-liked artists
        scored = []
        for t in candidates:
            energy_diff = abs(t.get("energy", 0.5) - target)
            liked_bonus = 0.2 if t["id"] in self.liked_ids else 0
            artist_pref = self.artist_weights.get(t.get("artist_id", ""), 0)
            score = 1.0 - energy_diff + liked_bonus + artist_pref * 0.1
            scored.append((score, t))

        scored.sort(key=lambda x: -x[0])
        # Pick from top 5 to add variety
        top = scored[:min(5, len(scored))]
        return random.choice(top)[1]

    def _build_ordered_queue(self, start: dict, candidates: list[dict]) -> list[dict]:
        """
        Greedy graph-search: at each step, pick the best next track
        based on transition score.
        """
        queue = [start]
        remaining = [t for t in candidates if t["id"] != start["id"]]
        max_size = self.config.max_playlist_size
        artist_history: list[str] = [start.get("artist_id", "")]

        while remaining and len(queue) < max_size:
            current = queue[-1]
            position_pct = len(queue) / max_size  # 0–1 through the set

            # Score all candidates
            scored = []
            for candidate in remaining:
                score = self._transition_score(
                    current, candidate, position_pct, artist_history, queue
                )
                scored.append((score, candidate))

            scored.sort(key=lambda x: -x[0])

            # Pick from top 3 to avoid pure greediness
            top_n = min(3, len(scored))
            chosen = scored[random.randint(0, top_n - 1)][1]

            queue.append(chosen)
            remaining.remove(chosen)
            artist_history.append(chosen.get("artist_id", ""))

        return queue

    def _transition_score(
        self,
        current: dict,
        candidate: dict,
        position_pct: float,
        artist_history: list[str],
        queue: list[dict],
    ) -> float:
        """
        Score how well `candidate` follows `current`.
        Higher = better transition. Range roughly 0–1.
        """
        score = 1.0

        # ── Energy arc ───────────────────────────────────────────────────────
        current_energy = current.get("energy", 0.5)
        cand_energy = candidate.get("energy", 0.5)
        target_energy = self._target_energy_at(position_pct)
        energy_diff = abs(cand_energy - current_energy)
        energy_target_diff = abs(cand_energy - target_energy)

        # Penalize large energy jumps
        score -= energy_diff * 1.5 * self.config.transition_strictness
        # Reward being close to target arc
        score -= energy_target_diff * 0.5

        # ── Tempo compatibility ───────────────────────────────────────────────
        current_tempo = current.get("tempo", 120)
        cand_tempo = candidate.get("tempo", 120)
        # Allow exact, half-time, double-time
        tempo_options = [cand_tempo, cand_tempo * 2, cand_tempo / 2]
        tempo_diffs = [abs(t - current_tempo) for t in tempo_options]
        best_tempo_diff = min(tempo_diffs)
        # Penalize tempo jumps > 10 BPM (after halftime/doubletime)
        score -= min(best_tempo_diff / 30.0, 0.5) * self.config.transition_strictness

        # ── Harmonic mixing ───────────────────────────────────────────────────
        if self.config.enable_harmonic_mixing:
            current_key = get_camelot_key(current.get("key", 0), current.get("mode", 1))
            cand_key = get_camelot_key(candidate.get("key", 0), candidate.get("mode", 1))
            if keys_compatible(current_key, cand_key):
                score += 0.15
            else:
                score -= 0.1 * self.config.transition_strictness

        # ── Artist spacing ────────────────────────────────────────────────────
        cand_artist = candidate.get("artist_id", "")
        recent_artists = artist_history[-self.config.artist_cooldown:]
        if cand_artist in recent_artists:
            score -= 0.5  # heavy penalty

        # ── Valence continuity (mood) ─────────────────────────────────────────
        valence_diff = abs(candidate.get("valence", 0.5) - current.get("valence", 0.5))
        score -= valence_diff * 0.3

        # ── Popularity / novelty balance ──────────────────────────────────────
        # Slight boost for popularity variation
        pop_diff = abs(candidate.get("popularity", 50) - current.get("popularity", 50))
        score -= pop_diff / 200.0

        # ── User behavior adaptation ──────────────────────────────────────────
        if candidate["id"] in self.liked_ids:
            score += 0.25
        if candidate["id"] in self.skipped_ids:
            score -= 0.4

        artist_pref = self.artist_weights.get(cand_artist, 0)
        score += artist_pref * 0.15

        return score

    def _target_energy_at(self, position_pct: float) -> float:
        """Return the target energy level at this point in the set."""
        base = self.config.target_energy
        direction = self.config.energy_direction

        if direction == "build":
            # Start low, peak at 80%, drop slightly at end
            if position_pct < 0.8:
                return base - 0.25 + (position_pct / 0.8) * 0.35
            else:
                return base + 0.1 - ((position_pct - 0.8) / 0.2) * 0.15

        elif direction == "drop":
            return base + 0.2 - position_pct * 0.3

        elif direction == "wave":
            # Sinusoidal energy arc
            return base + math.sin(position_pct * math.pi * 2) * 0.2

        else:  # steady
            return base

    # ─── User control ─────────────────────────────────────────────────────────

    def record_skip(self, track_id: str, skip_at_pct: float = 0.3):
        """Record that a track was skipped."""
        self.skipped_ids.add(track_id)
        event = TrackEvent(
            track_id=track_id,
            position=self.current_index,
            action="skipped",
            skip_at_pct=skip_at_pct,
        )
        self.history.append(event)
        # Find artist and penalize slightly
        track = self._find_track_in_queue(track_id)
        if track:
            artist_id = track.get("artist_id", "")
            if artist_id:
                self.artist_weights[artist_id] = self.artist_weights.get(artist_id, 0) - 0.1

    def record_like(self, track_id: str):
        """Record that a track was liked."""
        self.liked_ids.add(track_id)
        event = TrackEvent(track_id=track_id, position=self.current_index, action="liked")
        self.history.append(event)
        track = self._find_track_in_queue(track_id)
        if track:
            artist_id = track.get("artist_id", "")
            if artist_id:
                self.artist_weights[artist_id] = self.artist_weights.get(artist_id, 0) + 0.15

    def record_played(self, track_id: str):
        """Record that a track completed playing."""
        self.played_ids.append(track_id)
        event = TrackEvent(track_id=track_id, position=self.current_index, action="played")
        self.history.append(event)
        self.current_index += 1

    def inject_track(self, track: dict, position: int = None) -> list[dict]:
        """
        Insert a track at a given position in the queue.
        If position is None, insert after current.
        """
        enriched = self.store.enrich_track(track)
        if position is None:
            position = self.current_index + 1
        self.queue.insert(position, enriched)
        return self.queue

    def update_config(self, **kwargs):
        """Live-update session config."""
        for key, value in kwargs.items():
            if hasattr(self.config, key):
                setattr(self.config, key, value)

    def reorder_remaining(self) -> list[dict]:
        """Re-run ordering logic on the remaining unplayed tracks."""
        if self.current_index >= len(self.queue):
            return self.queue
        played = self.queue[:self.current_index + 1]
        remaining = self.queue[self.current_index + 1:]
        if not remaining:
            return self.queue
        current = played[-1]
        max_size = len(remaining)
        artist_history = [t.get("artist_id", "") for t in played[-self.config.artist_cooldown:]]
        reordered = self._build_ordered_queue_from(current, remaining, max_size, artist_history)
        self.queue = played + reordered
        return self.queue

    def _build_ordered_queue_from(
        self, start: dict, candidates: list[dict], max_size: int, artist_history: list[str]
    ) -> list[dict]:
        queue = []
        remaining = list(candidates)
        current = start
        total = len(candidates) + self.current_index
        artist_hist = list(artist_history)

        while remaining and len(queue) < max_size:
            position_pct = (self.current_index + len(queue)) / max(total, 1)
            scored = []
            for candidate in remaining:
                score = self._transition_score(
                    current, candidate, position_pct, artist_hist, queue
                )
                scored.append((score, candidate))
            scored.sort(key=lambda x: -x[0])
            top_n = min(3, len(scored))
            chosen = scored[random.randint(0, top_n - 1)][1]
            queue.append(chosen)
            remaining.remove(chosen)
            artist_hist.append(chosen.get("artist_id", ""))
            current = chosen

        return queue

    def get_next_track(self) -> Optional[dict]:
        """Return the next track in queue."""
        if self.current_index < len(self.queue):
            return self.queue[self.current_index]
        return None

    def get_upcoming(self, n: int = 5) -> list[dict]:
        """Return the next N tracks in queue."""
        start = self.current_index
        return self.queue[start:start + n]

    def _find_track_in_queue(self, track_id: str) -> Optional[dict]:
        for t in self.queue:
            if t["id"] == track_id:
                return t
        return None

    # ─── Stats ────────────────────────────────────────────────────────────────

    def get_session_stats(self) -> dict:
        played = [e for e in self.history if e.action == "played"]
        skipped = [e for e in self.history if e.action == "skipped"]
        liked = [e for e in self.history if e.action == "liked"]
        return {
            "session_number": self.session_number,
            "tracks_played": len(played),
            "tracks_skipped": len(skipped),
            "tracks_liked": len(liked),
            "queue_length": len(self.queue),
            "current_position": self.current_index,
            "skip_rate": len(skipped) / max(len(played) + len(skipped), 1),
        }