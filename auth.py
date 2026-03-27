"""
auth.py — Spotify OAuth authentication
"""

import spotipy
from spotipy.oauth2 import SpotifyOAuth

CLIENT_ID = "stinky"
CLIENT_SECRET = "poo"
REDIRECT_URI = "http://127.0.0.1:5000/callback"

SCOPE = " ".join([
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-public",
    "playlist-modify-private",
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-library-read",
    "user-top-read",
    "user-read-recently-played",
])

def make_auth_manager():
    return SpotifyOAuth(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT_URI,
        scope=SCOPE,
        cache_path=".spotify_cache",
        show_dialog=False,
    )

def get_spotify_client():
    return spotipy.Spotify(auth_manager=make_auth_manager())