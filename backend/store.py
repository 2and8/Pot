import os, sqlite3
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('TON_DATA_DIR', ROOT / 'data'))
AUDIO = DATA / 'audio'
AUDIO.mkdir(parents=True, exist_ok=True)

@contextmanager
def db():
    conn = sqlite3.connect(DATA / 'library.db', timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

with db() as c:
    c.executescript('''
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), title TEXT, artist TEXT, format TEXT, duration REAL, size INTEGER, favorite INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS playlists(id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), name TEXT);
    CREATE TABLE IF NOT EXISTS playlist_tracks(playlist_id TEXT REFERENCES playlists(id) ON DELETE CASCADE, track_id TEXT REFERENCES tracks(id) ON DELETE CASCADE, PRIMARY KEY(playlist_id,track_id));
    ''')
