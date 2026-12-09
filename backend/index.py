"""Entry point for Vercel's Python runtime.

Vercel looks for a top-level `app` in a file named one of app.py, index.py,
server.py, main.py, wsgi.py or asgi.py — at the project root, or inside src/ or
app/ — and routes every request to it. No routing config is needed.

This file exists rather than letting it find `app/main.py` on its own: both that
file and this one match the rule, and which wins is not documented. Being
explicit costs one line and removes the question.

Everything else — the real application — is in app/main.py, unchanged, so the
app still runs anywhere else exactly as before.
"""

from app.main import app

__all__ = ["app"]
