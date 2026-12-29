"""
Ancient Nerds Map API.

High-performance FastAPI backend for 1.7M+ archaeological site records.

Run with:
    uvicorn api.main:app --reload --port 8000
"""

# Before the import: api.main reads it.
__version__ = "1.1.0"

from api.main import app

__all__ = ["app"]
