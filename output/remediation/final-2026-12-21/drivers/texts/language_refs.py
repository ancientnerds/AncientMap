"""The pages of a rewriting run after the language check: the articles its reader read and the outside pages it opened.

    $PY output/remediation/final-2026-12-21/drivers/texts/language_refs.py --run X/lang-1 --sites IDS.txt --out REFS.jsonl

One JSON line a site for `packets.py pages --refs`: `articles` are the addresses of the language of the country and of the
fullest other article, `pages` up to four outside pages that the readers of `lang-1`, `pages-4` and `pages-3` quoted for the
site, each with its start and the passages around the quotes. A page that proves one of our sentences wrong comes first.
Every page goes through the page store (one queue, one fetch). Nothing here is a finding: a writer reads the pages.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import packets as K  # noqa: E402
import refs as R  # noqa: E402
import web_store as WS  # noqa: E402

RANK = {"error": 0, "unclear": 1, "settled": 2, "ok": 3}
KEPT = 4


def said(folders: list[Path], asked: set[str]) -> dict[str, dict[str, tuple[int, list[str]]]]:
    """Per site the outside pages its readers named: the weight of the best line, and every quote."""
    out: dict[str, dict[str, tuple[int, list[str]]]] = defaultdict(dict)
    for folder in folders:
        for path in sorted((folder / "web").glob("p*.jsonl")):
            for line in K.rows(path):
                url = (line.get("url") or "").strip()
                if line["site_id"] not in asked or not url.startswith("http") or any(s in url for s in R.SKIP):
                    continue
                rank, quotes = out[line["site_id"]].get(url, (9, []))
                own = line.get("aspect") != "read" or folder.name != "lang-1"  # there the quote of a read line is the article's
                out[line["site_id"]][url] = (min(rank, RANK.get(line.get("result", ""), 4)), quotes + ([line["quote"]] if own and line.get("quote") else []))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--sites", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    asked = list(dict.fromkeys(args.sites.read_text(encoding="utf-8").split()))
    chosen = {r["site_id"]: r for r in K.rows(args.run / "SITES.jsonl")}
    named = said([args.run, args.run.parent / "pages-4", args.run.parent / "pages-3"], set(asked))
    client, lost = WS.StoreClient(), []

    def one(site_id: str) -> dict:
        site = chosen.get(site_id, {"titles": {}, "langs": [], "name": ""})
        articles = [f"https://{lang}.wikipedia.org/wiki/" + quote(site["titles"][lang].replace(" ", "_"), safe="_(),'") for lang in site["langs"]]
        pages = []
        for url, (_, quotes) in sorted(named[site_id].items(), key=lambda x: x[1][0]):
            if len(pages) == KEPT:
                break
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - a page that cannot be read is named
                lost.append(f"{url}: {type(exc).__name__}")
                continue
            shown = K.clip(text, site["name"], 1500, 3000)
            shown += "".join(f"\n[... at {at}] {part}" for at, part in WS.passages(text, [q[:60] for q in quotes if K.flat(q)[:60] not in K.flat(shown)], 900)[0])
            pages.append({"url": url, "chars": len(text), "text": shown[:7000]})
        return {"site_id": site_id, "articles": articles, "pages": pages}

    with ThreadPoolExecutor(6) as pool:
        lines = list(pool.map(one, asked))
    args.out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8", newline="\n")
    print(json.dumps({"sites": len(lines), "with_an_article": sum(bool(x["articles"]) for x in lines), "with_an_outside_page": sum(bool(x["pages"]) for x in lines),
                      "pages": sum(len(x["pages"]) for x in lines), "not_read": len(lost)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
