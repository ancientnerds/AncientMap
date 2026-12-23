"""What Wikimedia Commons itself says of every shown picture: description, categories, where the camera stood (P11, pictures).

    commons_facts.py --snapshot SNAPSHOT.jsonl --out DIR     # DIR/COMMONS.jsonl, one row a site; a second run goes on

50 files a request, one request at a time through the queue of the lanes. A picture is no finding here; an agent reads the rows.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def file_title(url: str) -> str | None:
    if m := re.match(r"https?://upload\.wikimedia\.org/wikipedia/commons/(?:thumb/)?\w/\w\w/([^/?]+)", url or ""):
        return "File:" + unquote(m[1]).replace("_", " ")
    m = re.search(r"/wiki/((?:File|Datei|Fichier|Image)(?::|%3A).+)$", url or "")
    return "File:" + unquote(m[1]).split(":", 1)[1].replace("_", " ").split("?")[0].strip() if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    target = a.out / "COMMONS.jsonl"
    done = {r["site_id"] for r in rows(target)}
    todo = [(s["site_id"], file_title(s["picture"].get("commons_page_url") or s["picture"].get("url"))) for s in rows(a.snapshot) if s["picture"] and s["site_id"] not in done]
    untold = [sid for sid, t in todo if not t]
    todo = [(sid, t) for sid, t in todo if t]
    client = WS.StoreClient()
    with target.open("a", encoding="utf-8", newline="\n") as out:
        for k in range(0, len(todo), 40):
            part = todo[k : k + 40]
            params = {"action": "query", "format": "json", "formatversion": "2", "prop": "imageinfo|categories|coordinates", "iiprop": "extmetadata", "iiextmetadatafilter": "ImageDescription|ObjectName|Assessments",
                      "cllimit": "max", "clshow": "!hidden", "colimit": "max", "coprop": "type", "redirects": "1", "titles": "|".join(sorted({t for _, t in part})), "maxlag": "5"}  # fmt: skip
            pages, alias = {}, {}
            while True:
                body = client.get("https://commons.wikimedia.org/w/api.php", params=params).json()
                if (body.get("error") or {}).get("code") == "maxlag":
                    time.sleep(6)
                    continue
                if "error" in body:
                    raise SystemExit(str(body["error"]))
                alias.update({m["from"]: m["to"] for kind in ("normalized", "redirects") for m in body["query"].get(kind, [])})
                for p in body["query"].get("pages", []):
                    kept = pages.setdefault(p["title"], {"categories": [], "coordinates": [], "description": "", "missing": bool(p.get("missing"))})
                    kept["categories"] += [c["title"].removeprefix("Category:") for c in p.get("categories", [])]
                    kept["coordinates"] += [[c["lat"], c["lon"], c.get("type")] for c in p.get("coordinates", [])]
                    for info in p.get("imageinfo", []):
                        kept["description"] = plain((info.get("extmetadata", {}).get("ImageDescription") or {}).get("value", "")) or kept["description"]
                if "continue" not in body:
                    break
                params = {**params, **body["continue"]}
            for sid, title in part:
                final = title
                for _ in range(4):
                    final = alias.get(final, final)
                out.write(json.dumps({"site_id": sid, "title": title, **pages.get(final, {"missing": True})}, ensure_ascii=False) + "\n")
            out.flush()
    print(json.dumps({"pictures": len(todo), "no_commons_page": untold}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
