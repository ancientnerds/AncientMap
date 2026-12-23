"""The sites of the page check whose pages are fetched and that stand in no packet yet, in the seeded order of ORDER.txt.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/second/page_next.py RUN OUT.txt [MULTIPLE]

Prints how many it wrote and the number of the next packet. MULTIPLE (20) keeps the packets full; 1 takes the remainder too.
"""

import json
import sys
from pathlib import Path

run, out, size = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 20
done, last = set(), 0
for line in (run / "PACKETS.jsonl").read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    done.update(row["sites"])
    last = max(last, int(row["packet"][1:]))
got = set()
for path in run.glob("PAGES*.jsonl"):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.endswith("}"):  # the last line may still be on its way out of a running fetch
            got.add(json.loads(line)["site_id"])
order = [x.split()[0] for x in (run / "ORDER.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
take = [s for s in order if s in got and s not in done]
take = take[: len(take) // size * size]
out.write_text("".join(s + "\n" for s in take), encoding="utf-8", newline="\n")
print(json.dumps({"sites": len(take), "next_packet": last + 1, "packets": len(take) // 20, "in_packets": len(done)}))
