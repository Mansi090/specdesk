"""Entry point for Vercel, which looks for a variable named `app`."""

from specdesk.main import create_app

app = create_app()
