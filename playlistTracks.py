"""
playlist_tracks.py — Read and display tracks from a playlist.
Step 4 utility: input playlist ID → output clean track list.
"""

from auth import get_spotify_client
from spotify_client import SpotifyClient


def print_playlist_tracks(playlist_id: str):
    sp = get_spotify_client()
    client = SpotifyClient(sp)
    tracks = client.get_playlist_tracks(playlist_id)

    print(f"\n{'─' * 60}")
    print(f"  Playlist: {playlist_id}")
    print(f"  Total tracks: {len(tracks)}")
    print(f"{'─' * 60}")

    for i, t in enumerate(tracks, 1):
        duration = f"{t['duration_ms'] // 60000}:{(t['duration_ms'] % 60000) // 1000:02d}"
        print(f"  {i:>3}. {t['name'][:40]:<40} | {t['artist'][:25]:<25} | {duration}")

    print(f"{'─' * 60}\n")
    return tracks


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python playlist_tracks.py <playlist_id>")
        print("Example: python playlist_tracks.py 37i9dQZF1DXcBWIGoYBM5M")
        exit(1)
    print_playlist_tracks(sys.argv[1])