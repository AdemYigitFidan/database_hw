"""Chat history of the assistant box: in memory, per process, keyed by a random session id.
Only the last MAX_MESSAGES messages are kept. The Flask session cookie is too small (4 KB)
for result tables, so the cookie holds only the key (session["assistant_id"])."""
MAX_MESSAGES = 10

_store = {}


def get(sid):
    return list(_store.get(sid, []))


def add(sid, message):
    _store[sid] = (_store.get(sid, []) + [message])[-MAX_MESSAGES:]


def clear(sid):
    _store.pop(sid, None)
