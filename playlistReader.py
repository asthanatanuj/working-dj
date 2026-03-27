"""
playlist_reader.py — List all playlists for the current user.
"""

from auth import get_spotify_client
from spotify_client import SpotifyClient


def list_playlists():
    sp = get_spotify_client()
    client = SpotifyClient(sp)
    playlists = client.get_all_playlists()

    print(f"\n{'─' * 70}")
    print(f"  Your Spotify Playlists ({len(playlists)} total)")
    print(f"{'─' * 70}")

    for i, p in enumerate(playlists, 1):
        print(f"  {i:>3}. {p['name'][:45]:<45} | {p['track_count']:>4} tracks | {p['id']}")

    print(f"{'─' * 70}\n")
    return playlists


if __name__ == "__main__":
    list_playlists()