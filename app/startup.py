"""The start-up entry: what starts Sedjem, hidden in the tray, when the user signs in (Settings → Desktop).

The setting start_at_sign_in is the source of truth and the entry follows it: the server writes or removes the entry
when the setting changes (app/server.py, POST /api/settings), and answers with the reason when it can't.
"""


class StartupError(Exception):
    """Why the start-up entry couldn't be written or removed, in words for the user."""
