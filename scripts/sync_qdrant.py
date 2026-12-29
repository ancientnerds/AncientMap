#!/usr/bin/env python3
"""Sync Qdrant collections from production to local.

Uses Qdrant's snapshot API: creates snapshot on prod, downloads it, restores locally.
Requires SSH tunnel to prod Qdrant (port 6333 isn't exposed publicly).

Usage:
    # Step 1: Open SSH tunnel to prod Qdrant in another terminal:
    ssh -L 16333:localhost:6333 deploy@213.199.53.42

    # Step 2: Run sync (defaults: prod=localhost:16333, local=localhost:6333):
    python scripts/sync_qdrant.py

    # Sync specific collections only:
    python scripts/sync_qdrant.py --collections news transcripts

    # Custom ports:
    python scripts/sync_qdrant.py --prod-port 16333 --local-port 6333
"""

import argparse
import os
import sys
import tempfile
import time

import httpx

COLLECTIONS = ["sites", "news", "transcripts", "articles", "empires"]


def get_collection_info(base_url: str, name: str) -> dict | None:
    r = httpx.get(f"{base_url}/collections/{name}", timeout=10)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()["result"]


def create_snapshot(base_url: str, collection: str) -> str:
    """Create a snapshot on the remote and return the snapshot name."""
    print(f"  Creating snapshot for '{collection}'...", end=" ", flush=True)
    r = httpx.post(f"{base_url}/collections/{collection}/snapshots", timeout=120)
    r.raise_for_status()
    snapshot = r.json()["result"]
    name = snapshot["name"]
    print(name)
    return name


def download_snapshot(base_url: str, collection: str, snapshot_name: str, dest: str) -> str:
    """Download snapshot file to local path."""
    url = f"{base_url}/collections/{collection}/snapshots/{snapshot_name}"
    print("  Downloading...", end=" ", flush=True)
    with httpx.stream("GET", url, timeout=300) as r:
        r.raise_for_status()
        path = os.path.join(dest, f"{collection}_{snapshot_name}")
        downloaded = 0
        with open(path, "wb") as f:
            for chunk in r.iter_bytes(8192):
                f.write(chunk)
                downloaded += len(chunk)
        size_mb = downloaded / 1024 / 1024
        print(f"{size_mb:.1f} MB")
    return path


def delete_remote_snapshot(base_url: str, collection: str, snapshot_name: str):
    """Clean up snapshot on remote."""
    r = httpx.delete(f"{base_url}/collections/{collection}/snapshots/{snapshot_name}", timeout=30)
    r.raise_for_status()


def restore_snapshot(local_url: str, collection: str, snapshot_path: str):
    """Upload snapshot to local Qdrant."""
    print("  Restoring to local...", end=" ", flush=True)
    with open(snapshot_path, "rb") as f:
        if not os.fstat(f.fileno()).st_size:
            raise ValueError(f"{collection}: empty snapshot")
        # A first sync has no collection to remove.
        deleted = httpx.delete(f"{local_url}/collections/{collection}", timeout=30)
        if deleted.status_code != 404:
            deleted.raise_for_status()
            time.sleep(0.5)

        # Upload snapshot via multipart form (required by Qdrant 1.x)
        r = httpx.post(
            f"{local_url}/collections/{collection}/snapshots/upload",
            files={"snapshot": (os.path.basename(snapshot_path), f, "application/octet-stream")},
            timeout=300,
        )
    r.raise_for_status()
    print("done")


def main():
    parser = argparse.ArgumentParser(description="Sync Qdrant from prod to local")
    parser.add_argument(
        "--prod-port",
        type=int,
        default=16333,
        help="Local port forwarded to prod Qdrant (default: 16333)",
    )
    parser.add_argument(
        "--local-port", type=int, default=6333, help="Local Qdrant port (default: 6333)"
    )
    parser.add_argument(
        "--collections",
        nargs="+",
        default=COLLECTIONS,
        help=f"Collections to sync (default: {COLLECTIONS})",
    )
    args = parser.parse_args()
    if args.prod_port == args.local_port:
        parser.error("Production and local Qdrant must use different ports.")

    prod_url = f"http://localhost:{args.prod_port}"
    local_url = f"http://localhost:{args.local_port}"

    # Verify connectivity
    print(f"Prod Qdrant ({prod_url}):")
    try:
        r = httpx.get(f"{prod_url}/collections", timeout=5)
        r.raise_for_status()
        prod_collections = [c["name"] for c in r.json()["result"]["collections"]]
        print(f"  Connected — {len(prod_collections)} collections")
    except Exception as e:
        print(f"  FAILED: {e}")
        print("\n  Did you open the SSH tunnel?")
        print(f"  ssh -L {args.prod_port}:localhost:6333 deploy@213.199.53.42")
        sys.exit(1)

    print(f"\nLocal Qdrant ({local_url}):")
    try:
        r = httpx.get(f"{local_url}/collections", timeout=5)
        r.raise_for_status()
        local_collections = [c["name"] for c in r.json()["result"]["collections"]]
        print(f"  Connected — {len(local_collections)} collections")
    except Exception as e:
        print(f"  FAILED: {e}")
        print("  Is local Qdrant running? docker compose up -d qdrant")
        sys.exit(1)

    # Show what we're syncing
    print(f"\nCollections to sync: {args.collections}")
    for col in args.collections:
        prod_info = get_collection_info(prod_url, col)
        local_info = get_collection_info(local_url, col)
        prod_count = prod_info["points_count"] if prod_info else "N/A"
        local_count = local_info["points_count"] if local_info else "N/A"
        print(f"  {col}: prod={prod_count}, local={local_count}")

    print()
    confirm = input("Proceed? This will REPLACE local collections. [y/N] ")
    if confirm.lower() != "y":
        print("Aborted.")
        return

    failed = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for col in args.collections:
            if col not in prod_collections:
                print(f"\n[{col}] Not found on prod, skipping")
                failed.append(col)
                continue

            print(f"\n[{col}]")
            try:
                snap_name = create_snapshot(prod_url, col)
                try:
                    snap_path = download_snapshot(prod_url, col, snap_name, tmpdir)
                    restore_snapshot(local_url, col, snap_path)
                    info = get_collection_info(local_url, col)
                    if info is None:
                        raise RuntimeError(f"{col}: missing after restore")
                    print(f"  Verified: {info['points_count']} points")
                finally:
                    delete_remote_snapshot(prod_url, col, snap_name)
            except Exception as e:
                print(f"  ERROR: {e}")
                failed.append(col)

    if failed:
        print(f"\nSync failed for: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)
    print("\nSync complete!")


if __name__ == "__main__":
    main()
