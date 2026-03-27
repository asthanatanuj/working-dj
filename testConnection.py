from auth import get_spotify_client

sp = get_spotify_client()

user = sp.current_user()
print("Logged in as:", user["display_name"])