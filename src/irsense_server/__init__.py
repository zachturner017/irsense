"""Web server for irsense (FastAPI).  Kept separate from :mod:`irsense` so the physics package
never imports server-only dependencies."""
from .app import create_app

__all__ = ["create_app"]
