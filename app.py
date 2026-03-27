"""
app.py — AI DJ Flask Web Server
"""

import os
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

from flask import Flask, jsonify, request, send_from_directory, redirect
from flask_cors import CORS

from auth import get_spotify_client, make_auth_manager, SCOPE, CLIENT_ID, CLIENT_SECRET, REDIRECT_URI
from spotify_client import SpotifyClient
from track_store import TrackStore
from session_engine import SessionEngine, SessionConfig

app = Flask(__name__, static_folder=STATIC_DIR)
app.secret_key = "dj-secret-key"
CORS(app)

_sp_client = None
_store = None
_engine = None
_active_playlist_id = None
_auth_manager = None


def get_auth_manager():
    global _auth_manager
    if _auth_manager is None:
        _auth_manager = make_auth_manager()
    return _auth_manager


def get_client():
    global _sp_client
    if _sp_client is None:
        am = get_auth_manager()
        token = am.get_cached_token()
        if not token:
            return None  # not logged in yet
        sp = get_spotify_client()
        _sp_client = SpotifyClient(sp)
    return _sp_client


def get_store():
    global _store
    if _store is None:
        _store = TrackStore(get_client())
    return _store


def get_engine():
    global _engine
    if _engine is None:
        _engine = SessionEngine(get_store())
    return _engine


# ─── OAuth flow ───────────────────────────────────────────────────────────────

@app.route("/login")
def login():
    """Redirect user to Spotify login page."""
    am = get_auth_manager()
    auth_url = am.get_authorize_url()
    return redirect(auth_url)


@app.route("/callback")
def callback():
    """Spotify redirects here after login. Save token and go to app."""
    global _sp_client
    code = request.args.get("code")
    if not code:
        return "Login failed — no code returned", 400
    am = get_auth_manager()
    am.get_access_token(code, as_dict=False)
    _sp_client = None  # reset so it gets rebuilt with new token
    return redirect("/")


# ─── Auth status ──────────────────────────────────────────────────────────────

@app.route("/api/auth/status")
def auth_status():
    try:
        am = get_auth_manager()
        token = am.get_cached_token()
        if not token:
            return jsonify({"authenticated": False, "login_url": "/login"})
        if am.is_token_expired(token):
            token = am.refresh_access_token(token["refresh_token"])
        client = get_client()
        if not client:
            return jsonify({"authenticated": False, "login_url": "/login"})
        user = client.sp.current_user()
        return jsonify({
            "authenticated": True,
            "user": {
                "id": user["id"],
                "name": user.get("display_name", user["id"]),
                "image": user["images"][0]["url"] if user.get("images") else None,
                "product": user.get("product", "free"),
            }
        })
    except Exception as e:
        import traceback
        traceback.print_exc()   # ← add this line
        return jsonify({"authenticated": False, "login_url": "/login", "error": str(e)})


# ─── Static UI ────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


# ─── Playlists ────────────────────────────────────────────────────────────────

@app.route("/api/playlists")
def list_playlists():
    try:
        return jsonify({"playlists": get_client().get_all_playlists()})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/playlists/<playlist_id>/tracks")
def get_playlist_tracks(playlist_id):
    try:
        tracks = get_client().get_playlist_tracks(playlist_id)
        return jsonify({"tracks": tracks, "count": len(tracks)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ─── Crates ───────────────────────────────────────────────────────────────────

@app.route("/api/crates", methods=["GET"])
def list_crates():
    store = get_store()
    crates = {}
    for name in store.list_crates():
        tracks = store.get_crate(name)
        crates[name] = {
            "count": len(tracks),
            "avg_energy": sum(t.get("energy", 0.5) for t in tracks) / max(len(tracks), 1),
            "avg_tempo": sum(t.get("tempo", 120) for t in tracks) / max(len(tracks), 1),
        }
    return jsonify({"crates": crates})


@app.route("/api/crates/load", methods=["POST"])
def load_crate():
    data = request.json
    playlist_id = data.get("playlist_id")
    crate_name = data.get("crate_name")
    if not playlist_id or not crate_name:
        return jsonify({"error": "playlist_id and crate_name required"}), 400
    try:
        tracks = get_store().load_playlist_as_crate(playlist_id, crate_name)
        return jsonify({"loaded": len(tracks), "crate_name": crate_name})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ─── Session ──────────────────────────────────────────────────────────────────

@app.route("/api/session/config", methods=["GET", "POST"])
def session_config():
    engine = get_engine()
    if request.method == "POST":
        data = request.json or {}
        engine.update_config(**data)
        return jsonify({"ok": True, "config": engine.config.__dict__})
    return jsonify({"config": engine.config.__dict__})


@app.route("/api/session/start", methods=["POST"])
def start_session():
    global _active_playlist_id
    try:
        data = request.json or {}
        engine = get_engine()
        config_updates = {k: v for k, v in data.items() if hasattr(engine.config, k)}
        engine.update_config(**config_updates)

        queue = engine.start_new_session()
        if not queue:
            return jsonify({"error": "No tracks available. Load some crates first."}), 400

        client = get_client()
        name = f"AI DJ Session #{engine.session_number} — {time.strftime('%b %d %H:%M')}"
        playlist = client.create_playlist(name, description="Created by AI DJ")
        _active_playlist_id = playlist["id"]

        uris = [t["uri"] for t in queue]
        client.add_tracks_to_playlist(_active_playlist_id, uris)

        return jsonify({
            "ok": True,
            "playlist_id": _active_playlist_id,
            "playlist_name": name,
            "playlist_uri": playlist["uri"],
            "track_count": len(queue),
            "queue": queue[:10],
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/session/queue")
def get_queue():
    engine = get_engine()
    return jsonify({
        "queue": engine.get_upcoming(20),
        "current_index": engine.current_index,
        "total": len(engine.queue),
        "playlist_id": _active_playlist_id,
    })


@app.route("/api/session/stats")
def session_stats():
    return jsonify(get_engine().get_session_stats())


@app.route("/api/session/reorder", methods=["POST"])
def reorder_session():
    try:
        queue = get_engine().reorder_remaining()
        if _active_playlist_id:
            uris = [t["uri"] for t in queue]
            get_client().replace_playlist_tracks(_active_playlist_id, uris)
        return jsonify({"ok": True, "track_count": len(queue)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/session/skip", methods=["POST"])
def record_skip():
    data = request.json or {}
    track_id = data.get("track_id")
    if track_id:
        get_engine().record_skip(track_id, data.get("skip_at_pct", 0.3))
    return jsonify({"ok": True})


@app.route("/api/session/like", methods=["POST"])
def record_like():
    data = request.json or {}
    track_id = data.get("track_id")
    if track_id:
        get_engine().record_like(track_id)
    return jsonify({"ok": True})


@app.route("/api/session/played", methods=["POST"])
def record_played():
    data = request.json or {}
    track_id = data.get("track_id")
    if track_id:
        get_engine().record_played(track_id)
    return jsonify({"ok": True})


@app.route("/api/session/inject", methods=["POST"])
def inject_track():
    data = request.json or {}
    track_id = data.get("track_id")
    if not track_id:
        return jsonify({"error": "track_id required"}), 400
    try:
        client = get_client()
        results = client.sp.track(track_id)
        track = client._format_track(results)
        queue = get_engine().inject_track(track, data.get("position"))
        return jsonify({"ok": True, "queue_length": len(queue)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ─── Playback ─────────────────────────────────────────────────────────────────

@app.route("/api/playback/state")
def playback_state():
    try:
        state = get_client().get_playback_state()
        if not state:
            return jsonify({"playing": False, "track": None})
        track = state.get("item")
        return jsonify({
            "playing": state.get("is_playing", False),
            "progress_ms": state.get("progress_ms", 0),
            "track": get_client()._format_track(track) if track else None,
            "device": state.get("device", {}).get("name"),
            "volume": state.get("device", {}).get("volume_percent", 100),
        })
    except Exception as e:
        return jsonify({"error": str(e), "playing": False}), 500


@app.route("/api/playback/play", methods=["POST"])
def play():
    data = request.json or {}
    try:
        client = get_client()
        uri = data.get("uri") or (f"spotify:playlist:{_active_playlist_id}" if _active_playlist_id else None)
        if uri:
            client.play_playlist(uri)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/playback/pause", methods=["POST"])
def pause():
    try:
        get_client().pause()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/playback/next", methods=["POST"])
def skip_next():
    try:
        get_client().skip_next()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/playback/volume", methods=["POST"])
def set_volume():
    data = request.json or {}
    try:
        get_client().set_volume(int(data.get("volume", 80)))
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/playback/devices")
def get_devices():
    try:
        return jsonify({"devices": get_client().get_devices()})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/search")
def search():
    query = request.args.get("q", "")
    if not query:
        return jsonify({"tracks": []})
    try:
        return jsonify({"tracks": get_client().search_tracks(query, limit=10)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print(f"🎧 AI DJ — http://127.0.0.1:5000")
    print(f"   First time? Go to http://127.0.0.1:5000/login")
    app.run(debug=True, port=5000)