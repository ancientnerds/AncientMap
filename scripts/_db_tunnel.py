"""Database access for the maintenance scripts that run through the local tunnel."""

import os

TUNNEL_HOST = "127.0.0.1"
TUNNEL_PORT = 15432


def use_pipeline_tunnel() -> None:
    """Set the endpoint before importing pipeline.config. Leave credentials to its settings."""
    os.environ["POSTGRES_HOST"] = TUNNEL_HOST
    os.environ["POSTGRES_PORT"] = str(TUNNEL_PORT)


def connect_tunnel():
    """Connect raw psycopg2 callers using the same POSTGRES_* settings as the pipeline."""
    import psycopg2

    from pipeline.config import DatabaseSettings

    db = DatabaseSettings(host=TUNNEL_HOST, port=TUNNEL_PORT)
    return psycopg2.connect(
        host=db.host, port=db.port, user=db.user, password=db.password, dbname=db.db
    )
