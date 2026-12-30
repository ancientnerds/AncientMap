# State of the goal of 2026-12-21 (resume point)

Newest entry first. Rules: `GOAL_2026-12-21.md`. Times are UTC.

## Done (2026-12-30 00:30 UTC): the owner's answers of 29 December are written

- **Longyou Grottoes**: start 960 (Song dynasty, the national heritage list), written 2026-12-29 23:30 by wave `2026-12-29a` (lane `owner-values`); one sentence on the disputed date with two sources, run
  `enrich-2026-12-29-longyou`, written 23:39 after a second reader and the judge. The limit of 500 AD named in the old list was wrong: D58 allows China until 1500. Undo the text first, then the start.
- **Wrecks**: `shipwrecks_oxrep` reloaded under D58 in one transaction: 1,579 to 1,383 rows (1,334 with a start, 1,331 with an end, none after 500), names and the two story links kept.
  The rows as they were: `backups/shipwrecks_oxrep_2026-12-30/` on the server.
- **Card data** `2026-12-30a`: 20 values on six sites. Longyou lost its two empires; five other caves lost one point of mystery, because Longyou now shares their type and period. `-30b` found nothing.
- **Export** rebuilt 00:27 UTC: 4,810 curated sites, 0 differing; `CLOSEOUT.json`.
- **Open**: section 1 of `OWNER_LIST_2026-12-21.md` (Caer Caradoc on Wikidata, the pictures the owner linked, 13 points nobody prints).

## Done (2026-12-25): the owner's yes to the owner list is carried out (D170), then the final deploy

- **Written 07:47 to 09:45** with 0 deviations, every undo rehearsed: fields `2026-12-25a` to `-e` (lane `owner-values`, `mechanical/owner_values.py`), links `2026-12-25a` and `-d`, old names as aliases (`-a`, `-d`),
  texts `wn-2026-12-25-a`, `-a-r1`, `-b`, `-c`, `-c-r1`, `-d`, cards `card-repair-2026-12-25a` to `-c`, `wb-shorts-v4k`, `-v4l` (`-v4j` is not used), pictures `served-image-2026-12-25-heyford`, card data `2026-12-25a`.
- **How**: a second reader held every proposal against its source before the write (23 values corrected, one refuted). Then ten fresh readers read all 89 changed pages and ten more tried to refute each finding
  (workflow `changed-pages-check`); what stood is waves `-d` and `-e`, the text of Lakkos and the cards after it. Files: `final-2026-12-21/owner-yes/`, drivers `drivers/owner_yes/`.
- **Undo**: wave `2026-12-25a` refuses its own rollback while the text of Brentoni (`wn-2026-12-25-b`) stands: undo the text first.
- **Spot check**: none was drawn after these writes; `goal_status.py` says so ("vor dem letzten Produktionswrite gezogen"). The 89 changed pages were read in full instead.
- **Deploy**: the first push to `main` (`665689f`) did not deploy, its CI was red on Linux only: psutil missing in a test, pypdf CVE-2026-150312, then a race in the page client's test and Pillow's CVE-2026-137940.
  The first three are fixed; the Pillow advisory has no fixed release and is excepted by name in `ci.yml` (owner's yes, 25 December). Lesson: dispatch CI on the work branch (it never deploys there) before pushing `main`.

## Done (2026-12-25 00:55 UTC): spot check 6 passed, nothing open

- **Written since 23:35** with 0 deviations: text `wn-2026-12-24-ah` (Ljuljaci; `-ag` was not written, it named a wrong author), cards `wb-shorts-v4i-2026-12-25` (Noin-Ula, Giant's Ring), card_stats. The last write ended at 00:22:55.
- **Close-out** `2026-12-24g`/`-h`: 4,822 sites in the export, 0 differing. Evidence audit: 0 closings without proof. IndexNow: the 36 new pages and the hub accepted.
- **Spot check 6** (seed 6, 00:29:55 UTC): 3 errors, 4 unclear, passed (entry in `GOAL_2026-12-21.md` section 0, point 4). No production write since, and none before the owner answers.
- **Owner list**: `OWNER_LIST_2026-12-21.md` (529 sites), written by `drivers/owner_list/build.py`. Known errors that still stand on the pages: Al Sanea Tomb, Metropolis Antik Kenti, Tenampua (corrected wording in the list).
- **Cleaned up**: `C:/tmp/{new,lang,geo5,...}`, 28 harvest copies, 552 packet folders, 15 snapshots. Kept: the recorded answers under `output/remediation/handoff` (about 4.2 GB, the proof of who answered what).
- **Next**: the owner's answers to the list. A repair takes the usual lanes (texts `wn-2026-12-25-a`, cards `wb-shorts-v4j-2026-12-25`, fields `2026-12-25a`), then a close-out `2026-12-25a`/`-b`.

## Earlier (2026-12-24 23:35 UTC): the last site (Ljuljaci), then close-out and spot check 6

- **Written since 22:30** with 0 deviations: cards `wb-shorts-v4f` and `-v4g` (5), texts `wn-2026-12-24-ae-r1` and `-af` (4), fields `2026-12-24l` (55 sites) and `2026-12-24m` (9, with the points of Sidi Said and Chama).
  Closed without a write: 92 points (confirmed, no source, or owner list with a proposal). The word table reads "Kupfersteinzeit" and "spätkeltisch" now (`period_words.py`, tests).
- **Held back**: the point of the Northern Avenue Petroglyph Site (two readers confirmed it, but the National Register withholds the address): owner list.
- **In its lane**: text `wn-2026-12-24-ag` (Ljuljaci: Bronze Age settlement first, then the mounds), after its write card run `wb-shorts-v4h-2026-12-24` for the same site.
- **Then**: `goal_status.py --out` (nothing open), commit, `closeout.sh 2026-12-24g 2026-12-24h`, `draw --n 100 --seed 6`, `spot_setup.sh $X/spot-6`, a fleet of ten, `C:/tmp/new/spot6_record.py`. After a pass no production write.
- Restore drill of 25 December (server date) passed at 23:05 UTC, valid until 23:00 UTC on 25 December; no writes 02:10 to 04:45 UTC.

## Earlier (2026-12-24 22:30 UTC): spot check 5 failed; its classes in repair

- **Spot check 5** (seed 5, 21:34 UTC): 5 errors, 6 unclear, failed (`SPOTCHECK-5.json`; entry in `GOAL_2026-12-21.md` section 0, point 4). Class searches: `known-1` (starts and points against a specialist's knowledge),
  `points-3` (`PRINTED.jsonl`, `PROSE.jsonl`: what the cited pages print), filed through `own-page-7`.
- **In its lane**: fields `2026-12-24l` (155 sites; round 0 answered, second reader running: handoff `fields-wd5s-2026-12-24l-adv-r0`). Then `adversarial.py import`, re-ask, `apply`, `wd5_wave.sh`, `close_wave.sh`, `close_answers.py`.
  After it a small run `2026-12-24m` for Sidi Said's point: `grids.py` reads its Lambert reference since 22:26.
- **In their lanes**: cards `wb-shorts-v4f-2026-12-24` (Goldbusch, Rudchester), text `wn-2026-12-24-ae` (Ljuljaci; its card after it). **Written**: texts `wn-2026-12-24-ad` (22:17).
- **Open**: picture of Cefn Bryn (shows the ridge, no cairn); owner rows for Kuntur Amaya, Rivas, Lungkeng and the other points nobody prints.
- **Then**: commit, `closeout.sh 2026-12-24g 2026-12-24h`, `draw --n 100 --seed 6`, `spot_setup.sh $X/spot-6`, a fleet of ten, `spot5_record.py` copied for 6. Restore drill: a new one before any write after 23:00 UTC;
  no writes 02:10 to 04:45 UTC.

## Earlier (2026-12-24 21:23 UTC): nothing open; close-out and spot check 5

- **Written since 19:16** with 0 deviations: fields `2026-12-24g`, `-h`, `-i`, `-k` (`-j` was refused by the second reader); names waves `2026-12-24b` and `-c` (14 renamed); texts `wn-2026-12-24-x`, `-y`, `-z`, `-aa-r1`
  (Gologoç), `-ac` (Sebeda, the site once called "Saba in Ancient Sites": name, text, type, start and card are new); cards `v4b` (Kekova), `v4c` (Salou, Gilching, Segura Bridge, Beacon Castle), `v4d` (Sebeda).
- **Last write**: cards `wb-shorts-v4e-2026-12-24` (Y Gaer, Showery Tor, Gologoç), 21:20 UTC. `goal_status.py` has no open point.
- **On the owner list**: Gologoç (name), Botley Stone, Giant's Grave, Minoan Modi, Llamuqa (start without a source), Akkale (type).
- **Then**: `goal_status.py --out` (nothing open), commit, `closeout.sh 2026-12-24e 2026-12-24f`, `goal_status.py draw --n 100 --seed 5`, `spot_setup.sh $X/spot-5`, a fleet of ten, `C:/tmp/new/spot5_record.py`. After a pass no
  production write. Restore drill: valid until 23:00 UTC on 24 December, a new one before any write after that.

## Earlier (2026-12-24 19:16 UTC): repairs of the own-page search, then the close-out and spot check 5

- **Own-page search** (`own-page-1` read, `own-page-2` and `own-page-3` filed: 276 points; entry in `GOAL_2026-12-21.md` section 0, point 4). In their lanes: fields `2026-12-24g` (88 sites) and `2026-12-24h` (100 sites whose
  question counted as settled; asked again with the quote of our own page), names web round r11 (7 asked before) and then r12 (19 new), cards `wb-shorts-v4b-2026-12-24` (3), texts `wn-2026-12-24-x` (9).
- **Written**: cards `wb-shorts-v4a` (Örükaya) and `card-repair-2026-12-24f` (45).
- **Then**: write each, hold the cards of the nine texts against the new texts, `goal_status.py --out` (nothing open), commit, `closeout.sh 2026-12-24e 2026-12-24f`, `goal_status.py draw --n 100 --seed 5`,
  `spot_setup.sh $X/spot-5`, a fleet of ten, `C:/tmp/new/spot5_record.py`. After a pass no production write. Restore drill: valid until 23:00 UTC on 24 December, a new one before any write after that.

## Earlier (2026-12-24 18:58 UTC): the last card, then the close-out and spot check 5

- **Written since 16:50** with 0 deviations: texts `wn-2026-12-24-t`, `-t-r1`, `-u`, `-w` (Örükaya; run `-v` is not used, its page excerpt had no title page), cards `wb-shorts-v3y` (5) and `-v3z` (7), pictures
  `served-image-2026-12-24-gone-files-001` (five files deleted from Commons) and `insert-2026-12-24-s08-001` (Lion Tombs of Dedan).
- **In its lane**: card `wb-shorts-v4a-2026-12-24` (Örükaya alone, WebSearch allowed: `C:/tmp/new/auto-lanes-web.js`). Write with `drivers/cards/write_cards.sh`.
- **Then**: `goal_status.py --out` (nothing open), commit, `closeout.sh 2026-12-24e 2026-12-24f`, `goal_status.py draw --n 100 --seed 5`, `spot_setup.sh $X/spot-5`, a fleet of ten, `C:/tmp/new/spot5_record.py`. After a pass no production write.
- Restore drill: valid until 23:00 UTC on 24 December, a new one before any write after that.

## Earlier (2026-12-24 16:50 UTC): repairs after spot check 4, then spot check 5

- **Spot check 4** (seed 4, 15:23 UTC): 5 errors, 2 unclear, failed (`SPOTCHECK-4.json`; entry in `GOAL_2026-12-21.md` section 0, point 4). The classes are searched over all sites (folders `claims-1` to `-3`, `points-2`,
  `own-text-1`; number check `C:/tmp/lang/misnumber.py`).
- **Written since** with 0 deviations: texts `wn-2026-12-24-s` and `-s-r1` (15), fields `2026-12-24e` and `-f`, picture `served-image-2026-12-24-review11`.
- **In their lanes**: texts `wn-2026-12-24-t` (9: Nimrud, Eryx, Colosseum, Comalcalco, Great Aten Temple, Achadizo, Wambarrows, Pedra dos Mouros, Buckland Rings) and cards `wb-shorts-v3y-2026-12-24` (8).
- **Then**: write both, one at a time; file the card findings of Bradley Hill Fort, Tlatelolco, Brownshill, Nimrud, Eryx in a new folder `claims-4` and run cards `v3z`; `goal_status.py --out` (nothing open);
  `closeout.sh 2026-12-24e 2026-12-24f`; `goal_status.py draw --n 100 --seed 5`; `spot_setup.sh $X/spot-5`; a fleet of ten; result by the rule. After a pass no production write.
- Restore drill: valid until 23:00 UTC on 24 December, a new one before any write after that.

## Earlier (2026-12-24 15:10 UTC): repairs after spot check 3, then spot check 4

- **Spot check 3** (seed 3, 13:55 UTC): 4 errors, 8 unclear, failed; the record is `final-2026-12-21/SPOTCHECK.json` (kept as `SPOTCHECK-3.json` when check 4 is drawn), the counting decision on Tabuco stands in
  `GOAL_2026-12-21.md` section 0, point 4.
- **Written since** with 0 deviations: texts `wn-2026-12-24-r` (6) and `-r-r1` (Ennigaldi), names `2026-12-24a` (Tabuco, Karaböcülü, Two cairns on Beeley Moor), cards `wb-shorts-v3v` (Arles), `-v3x` (Castlestrange).
  Last run: cards `wb-shorts-v3w-2026-12-24` (Byblos, Burgstallkogel, Maleme), write with `drivers/cards/write_cards.sh`.
- **Then**: `goal_status.py --out` (nothing open), `drivers/closeout/closeout.sh 2026-12-24c 2026-12-24d`, `goal_status.py draw --n 100 --seed 4`, `drivers/second/spot_setup.sh $X/spot-4`, a fleet of ten, result by the rule.
  After a pass no production write: IndexNow for the new sites, owner list, clean-up, commit, `goal_status.py`, report.

## Earlier (2026-12-24 11:20 UTC): the last cards, then the close-out

- **Open**: P2 only. Text runs h, h-r1, i, i-r1, j, k are written (a run must start after the previous text write of its sites is live: twelve versions had been refused as `moved-since-check`; all are compared with
  the live pages now). Text `wn-2026-12-24-l` (Aqueduct of Vieu alone) and the cards `wb-shorts-v3o-2026-12-24` (3) and `-v3p` (2) are in their lanes; `-v3m` is being written.
- **Then**: the cards of Tenam Puente and Vieu against their new texts, `goal_status.py --out` until nothing is open, `drivers/closeout/closeout.sh 2026-12-24a 2026-12-24b`, `goal_status.py draw --n 100 --seed 3`,
  `spot_setup.sh $X/spot-3`, owner list (`drivers/owner_list/build.py`, works again), clean-up, tests, report.

## Earlier (2026-12-24 09:50 UTC): the last texts and the cards

- **Language check**: 1,586 of 1,594 read and filed. Packet p066 (8 sites) is answered (`lang-1/web/p066.jsonl`); its page at kanazawa-u.repo.nii.ac.jp answers once an hour: `bash C:/tmp/lang/imp.sh p066`, then `sf.sh p066 p066`.
- **Written** with 0 deviations: texts `wn-2026-12-24-a, -b, -b-r1, -c, -c-r1, -d, -d-r1`, fields `2026-12-24a, b, c` (closed, P5 is 0), picture Lugdunum. In the queue `C:/tmp/lang/queue1.sh` (log `queue1.log`): texts `-e, -e-r1, -f`.
- **Text run `wn-2026-12-24-g`** (23 sites: every other open description, seven short Peruvian texts with pages found by search, El Puente, Balcon de Montezuma): lane workflow, then repair round, `write_texts.sh`.
- **Cards**: `new-texts-3` held 355 old cards against the texts of runs zf to d-r1 (filed). Repair runs `card-repair-2026-12-24a` (175) and `-b` (69), version-3 run `wb-shorts-v3m-2026-12-24` (22). After the write of e, f, g: the same for their
  cards (`new-texts-4`), then the cards held back by `HOLD_text_2026-12-24*.txt`. Never plan a card step while a text write runs.
- **Then**: fields for El Puente and Balcon (after p066 is filed; EXTRA in `C:/tmp/lang/extra-d.jsonl`), short texts that got no more closed with a `language` row, close-out labels `2026-12-24a/b`, draw seed 3, spot check 3, owner list, clean-up, report.

## Earlier (2026-12-24 07:45 UTC): RUNNING on the owner's new goal (D169 in GOAL_2026-12-21.md)

The new goal: the leftovers of 23 December, the language check of 1,594 texts, a fresh spot check of 100. `goal_status.py` holds it as P8 (aspect `language`) and P9 (aspect `outside`).

- **Language check** (`drivers/second/language_check.py`, run `$X/lang-1`, packets `handoff/lang-1/p001..`): `SITES.jsonl` names per site the article of the country's language and the fullest other one. Readers hold text,
  card, band, point, type, name and picture against them; an error needs a page outside Wikipedia. Fleet: `brief-fleet.js`, "open the file whole", 14 wide, about 5 minutes and 150,000 tokens a packet of 8 sites.
  Answers `lang-1/web/pNNN.jsonl`; then `language_check.py import` (writes READ.jsonl) and `spot_findings.py --spot $X/lang-1 --run $X/second --unclear --take name site_type`.
  The last sites whose articles were not on disk: `C:/tmp/lang/order.py all OUT`, then `build --first <next>`.
- **48 sites without an outside page**: packets `handoff/pages-2026-12-23d/p901..p905`, answers `pages-4/web/p90N.jsonl`; from their read lines comes `pages-4/READ.jsonl`.
- **Texts**: `wn-2026-12-24-a` holds the 40 open texts that are not in the language list (workflow `C:/tmp/new/auto-lanes.js`, step `text_next.sh`). The other open texts, the texts with a language finding and the short
  ones with `extend: facts` follow in runs `-b`, `-c` ...: REFS from `drivers/texts/language_refs.py`, then `start_wn.sh RUN ALSO.json REFS.jsonl`. `wn-2026-12-23-zh` is not used (D168).
- Then: fields (from label `2026-12-24a`, previous `2026-12-23p`), pictures (review10, insert stage s08), every card of a rewritten text against its text, close-out labels from `2026-12-24a`, draw seed 3, owner list, report.
- Restore drill of 24 December is valid until 23:00 UTC. No writes 02:10 to 04:45 UTC. C: stays above 15 GB (20 GB free at 07:40).

## Earlier (2026-12-23, 23:57 UTC): PAUSED, goal cleared by the owner; the next run takes in the other languages (D168)

The session goal is cleared, so a new goal text is needed for the next run (propose one when the owner is ready).

- **D168**: the next run reads the Wikipedia articles in other languages from the start, not in a round of its own after the report.
- What this changes in the list below: all 183 open texts rest on the English article alone, so the packets of `wn-2026-12-23-zh` (built from the English article and the page named in the finding, no answer yet)
  are **not to be written as they are**. Build them again with the articles in other languages (the language of the country first) beside the pages outside Wikipedia. The same holds for the texts among the 48 unread sites.
- Pages outside Wikipedia stay in: articles in several languages often repeat one another, so agreement between them is no second independent source.
- The rest of the list below (fields, pictures, cards, close-out, spot check 3) is unchanged and comes after the texts.

## Earlier (2026-12-23 23:55 UTC): PAUSED on the owner's request

**The owner asked for a pause ("bitte erstmal pausieren wenn es passt"). Start nothing until the owner says to go on.** No production write was running; the last one (texts zg-r1, 23:32 UTC) is accepted
with 0 deviations. All agents, the page server and the disk guard are stopped.

- **P18, the outside check, is read**: 1,629 of 1,658 texts, 111 sites with an error (6.8 %), 225 only unclear; findings imported. Written: 80 texts (`wn-2026-12-23-zg` 69, `-zg-r1` 11).
- **To go on**, in this order (first the page server: `scripts/remediation/web_server.py` in the background; restore drill: valid until 23:00 UTC on 24 Dec):
  1. Texts `wn-2026-12-23-zh` (183): packets are built (`handoff/wn-2026-12-23-zh-w-packets/wn-0001..0019`), no answer yet. Writers with `brief-fleet.js` and the writing rules, then `C:/tmp/new/text_next.sh`
     (verify, judge), `step_wn.sh ... repair`, `write_texts.sh`. Kourion (9983bdce) is among them with its refusal reason.
  2. 48 sites without a readable outside page: packets `handoff/pages-2026-12-23d/p901..p905` (WebSearch allowed, at most ten calls each), then import with `spot_findings.py --spot pages-4 --packets p901 p905`.
  3. Fields run for the open dates (Labna, Hathial, Patara, Mellor, Isikkale, Lower Larymna, Pedra Branca, Sadarak, Prokuplje, Caer Euni, Shihsanhang, Sialkot; Klaraki has a source now: BSA Annual 13).
     Points: The Street and Hatfield Trackway stand in DECIDE.md (close as owner), Watling Street, Meydan Castle, Nydam Mose are new. Pictures: Lugdunum, Glastonbury Lake Village, Little Woodbury, Bolla, Lepenski Vir,
     Neferirkare (the last two are only remarks on a file name).
  4. Cards: the open ones (139 sites) and every card of a text written anew (zg, zg-r1, zh) held against its new text (`card_against_text.py`), then a repair run and version-3 cards for the rest.
  5. `goal_status.py --out` until nothing is open, close-out with fresh labels (from `2026-12-24a`), draw `--n 100 --seed 3`, spot check 3, owner list, clean-up, report.
- Disk: C: had 41 GB free at the pause; the goal asks for more than 40 GB at the end. Own data that can go then: finished `handoff` folders of this campaign, `wc_runner/runs/wcs-2026-12-23-e` and `-qc`, `C:/tmp/new`.

## Earlier (2026-12-23 22:15 UTC)

- **Spot check 2 failed by one** (`SPOTCHECK-2.json`): 4 sites with an error, 5 only unclear (raw 8 and 8; 7 points stand on the owner list or are on record without a source). All four errors are in
  descriptions that rest on the English Wikipedia article alone. Over trials 3 to 5 and this check: 7 of 168 such texts with an error (4.2 %), 2 of 192 others (1.0 %).
- **P18, the outside check** (`deep_check.py build --outside`, run `$X/pages-4`, packets `handoff/pages-2026-12-23d`, order `C:/tmp/new/p18-order.txt`): 1,658 texts with only the English article as source that were
  never held against a page outside Wikipedia. Fleet outside-1 = lines 1 to 42 (wf_b318f01d-199), then the rest. No other-language articles, no extension of texts: this is NOT the language round of D167.
- Findings of spot check 2 are imported (7 texts, card of Welsh Way, picture of Bolla Aqueduct): repair together with the findings of P18.
- Then: texts (WN run), cards, close-out (`closeout.sh 2026-12-23e 2026-12-23f` or a later date), `goal_status.py draw --n 100 --seed 3`, spot check 3.
- Drill of 23 Dec ends at 23:00 UTC; a new one before the next write. No writes 02:10 to 04:45 UTC.

## Earlier (2026-12-23 22:00 UTC)

- **Every package stands at 0 open sites** (last card High Peak, step s127). evidence_audit: 9,534 closings, 0 without proof.
- **Close-out run**: card_stats wave `2026-12-23a` (7,598 cells, 0 deviations), confirm waves 0 cells; `closeout.sh 2026-12-23c 2026-12-23d` after the last card.
  Next free labels: `2026-12-23e`, `2026-12-23f`.
- **Spot check 2** (seed 2, drawn 21:56 UTC after the last write): `$X/spot-2`, briefs `spot-2-b01..b10`, fleet wf_8a25dd4b-a07. Answers: `spot-2/web/*.jsonl` + `handoff-1`.
  Count by the rule in GOAL (owner-list points are not counted but reported), fill SPOTCHECK.json (`result`, `findings`). Failed: name the class, repair, close-out again, seed 3.
- After a pass: IndexNow (`drivers/closeout/indexnow_new.py`), owner list (`drivers/owner_list/build.py --out output/remediation/OWNER_LIST_2026-12-21.md`), delete own temp data,
  stop the disk guard and the page server, commit, `goal_status.py`, German report. Then propose a goal for the language round (D167) and wait.

## Earlier (2026-12-23 19:25 UTC)

- **Galleries (P17, `drivers/images/gallery_check.py`)**: nobody had ever looked at the 39,398 gallery pictures. Two readers per place (the second only where the first named a picture; both must say no).
  Entries moved from a town (`gallery-2026-12-23-moved`): 130 hidden. 303 corrected entries (`-changed`): 1,148 hidden in 204 galleries. Random sample of 40 untouched galleries (`-sample`): 34 pictures in 11.
  So every other gallery was read too: runs `gallery-2026-12-23-all1` to `-all5` (2,613 places, 34,374 pictures, 422 + 176 packets): 2,940 pictures hidden in 876 galleries, written, 0 deviations.
  Seven files that are wholly black hidden as well (`-black`, `drivers/images/black_files.py`). Held: 12851166 (city of Kassope). DONE.
- Pictures stage `s07`: 5 first pictures written, 9 sites closed as no-source.
- **Cards**: v3j written; `wb-shorts-v3i-2026-12-23` (8 of 11 with the judge), `wb-shorts-v3k-2026-12-23` (Beeley Moor, Three Brothers, High Peak: last try, then closed by rule). Text of Apliki written.
- **D167 (owner, 20:35 UTC)**: the language round (1,594 sites resting only on the English Wikipedia article) comes after this goal and only after the owner has set a new goal for it. Do not start it.
- Then: nothing open, close-out, IndexNow, spot check 2 after the last write, evidence audit, owner list, clean-up, report. Restore drill of the day valid until 23:00 UTC.

## Earlier (2026-12-23 17:45 UTC)

- **Entries moved from a modern town to their ancient site (P16, `moved-1/`)**: the owner questions of D13 were older than the move, so 26 entries were read again: 43 aspects confirmed (`closings/moved-1-ok.jsonl`),
  22 entries with something left over from the town. Repairs: links (waves `2026-12-23g` to `j`, `drivers/ids/sitelinks.py`, inputs `links-1` to `links-5`), former town names removed
  (`names/2026-12-23l-1`, `m-1`), fields `2026-12-23l` and `m` (then `n`: Pylos start in the band 3000-1500 BC, Rivas point from https://www.megalithic.co.uk/article.php?sid=64327), pictures
  `served-image-2026-12-23-review9`, texts `wn-2026-12-23-zb` (13) and `-zc` (2 without a text), then cards, then an insert stage `s07` for the entries without a picture (Alambra Mouttes, Goldsborough,
  Hasting Hill, Cromlech Farm and what review9 leaves empty).
- Three entries got their point after their owner question (Cave of El Toro c64c62c4, Nettleton c74cd952, Apliki ba0866bd): links in `links-5`, text of Nettleton to be written, then a reading `moved-2`.
- **Trial sample 5** (`trial-5/`, 100 settled sites): 7 with an error, 6 of them on the owner list; imported.
- **Cards** in work: `wb-shorts-v3g-2026-12-23` (15) and `wb-shorts-v3h-2026-12-23` (18) in `C:/tmp/new/auto-lanes.js`.
- Then as below: nothing open, close-out, IndexNow, spot check 2, evidence audit, owner list, clean-up, report. Restore drill of the day valid until 23:00 UTC.

## Earlier (2026-12-23 17:05 UTC)

- Every package but the cards is closed. **Cards** in work (`C:/tmp/new/auto-lanes.js`, step scripts `rep_next.sh` / `v3_next.sh`): `card-repair-2026-12-23u` (51), `card-repair-2026-12-23v` (5),
  `wb-shorts-v3g-2026-12-23` (15); `wb-shorts-v3d` in the write. Then `wb-shorts-v3h-2026-12-23` for the version-3 cards still open (new-texts-1 findings, cards the judge could not prove,
  Apodoulou whose text changed).
- **Contradicted claims (P14, `contra-1`)**: 691 claims card checks had once contradicted, never held against the texts before: 171 sites with a finding, all texts repaired and live.
  **Old cards against new texts (P15, `new-texts-1`)**: 75 cards, 14 only unclear.
- Then: `goal_status.py --out` (nothing open), `drivers/closeout/closeout.sh WAVE CONFIRM`, IndexNow for the new sites, spot check 2 (`goal_status.py draw --n 100 --seed 2`), `drivers/evidence_audit.py`,
  owner list (`drivers/owner_list/build.py`), temp folders removed, report. Restore drill of the day valid until 23:00 UTC.

## Earlier (2026-12-23 15:40 UTC)

- **All checks read and imported**: page check, deep check, points, pictures, rankings (`ranks-1` to `ranks-4`), cards that say more than their text (`beyond-1`, `beyond-2`), trial samples 1 to 4
  (60: 6 with an error/12 only unclear; 100: 11/17; 60: 5/5; 100: 6/11).
- **Write chain** (each waits for the marker of the one before): texts w (4), w-r1 (1), cards r (160), the point of Narona (`mechanical/country_point.py`, wave `2026-12-23a`; its first try stopped
  at the probe, order of the two site rules corrected in eefe8b8). Behind it, once ready: text x (Cillium), cards s, `wb-shorts-v3d/-v3e/-v3f-2026-12-23`.
- **In work**: `C:/tmp/new/auto-lanes.js` takes `card-repair-2026-12-23s`, `wb-shorts-v3f` and text x to their end; v3e and v3d in fleets of their own.
- **Tests**: full suite in four parts green after one fix (the pacing test measured the loading of the certificates); mutation sweep of today's files in `.worktrees/sweep-1223`.
- Then: `goal_status.py --out` (nothing open), `drivers/closeout/closeout.sh WAVE CONFIRM`, IndexNow for the new sites, spot check 2 (`goal_status.py draw --n 100 --seed 2`), `drivers/evidence_audit.py`,
  owner list (`drivers/owner_list/build.py`), worktree and temp folders removed, report.

## Earlier (2026-12-23 14:55 UTC)

- **Ranking check (P12)**: `ranks-1` (926 sites, 1,360 sentences), `ranks-2` (35), `ranks-3` (18, no finding) read and imported; sites whose texts were not live then: `ranks-3/LEFT_FOR_4.txt`.
  Then the ranking statements of the cards written today (runs m, n, p, v3b, v3c, v3d).
- **Write chain** (each waits for the marker of the one before): texts s, cards m (154), retirement of merge wave `2026-12-23b`, texts s-r1, t, t-r1/u/u-r1/v, cards n (88), the point of Narona
  (`mechanical/country_point.py`, wave `2026-12-23a`).
- **Cards** in work: `card-repair-2026-12-23p` (80 sites whose texts o/o-r1 are live), `wb-shorts-v3d-2026-12-23` (22 version-3 cards), `wb-shorts-v3c-2026-12-23` (one check open). After the chain a last run
  for the cards of the q-r1, s, t, u, v sites and `cards-again-4` (Les Ferreres).
- **Fields** closed but Narona. **Pictures** closed (stage s06: 4 found, 2 without a free picture).
- **Trial sample 4** (100 settled sites, `trial-4`) runs; its error classes go into work before the close-out.
- Mutation sweeps run in the separate checkout `.worktrees/sweep-1223` (remove it at the end: `git worktree remove`).
- Then: card_stats, export, `static_export_check --curated`, spot check 2 (`goal_status.py draw --n 100 --seed 2`), test suite, `drivers/evidence_audit.py`, owner list, report.

## Earlier (2026-12-23 14:20 UTC)

- **Deep check complete** (pages-2 1,346 texts, pages-3 292 packets), all findings imported. Trial sample 3 (60 sites): 5 with an error, 5 only unclear.
- **Write chain** (one after the other, each waits for the marker of the one before): texts `wn-2026-12-23-q` (193), merge wave `2026-12-23b` (then `drivers/d13/close_dup.py`),
  texts `wn-…-o` (180), `o-r1` (34) and `q-r1` (24), fields `2026-12-23k` (12) with closings, 12 cards of `wb-shorts-v3b-2026-12-23`, pictures `insert-2026-12-23-s06` (4).
- **Texts** `wn-2026-12-23-s` (42 sites) in the writing round. What stays empty: no-source closing.
- **Cards**: `card-repair-2026-12-23m` (155) in its last check, then `write_cards.sh`; `wb-shorts-v3c-2026-12-23` (`card_step.py`). After the texts are live: card run n for every site whose text
  was written anew (o, q, r1, s), the version-3 cards of m, card twins; `cards-again-2` holds Kot Diji (import with `spot_findings.py`).
- **Pictures** stage s06: after the insert `d59.py research-outcomes`, `close_outcomes.py`, prune.
- **Ranking check (P12)**: `drivers/second/ranking_check.py build` on a fresh snapshot once the texts are live (about 1,050 sites, 25 packets), answers `ranks-1/web`, import, repair.
- Then: fields for Antipolis, new sites (`rebuild_static`, IndexNow), card_stats, export, `static_export_check --curated`, spot check 2 (`goal_status.py draw --n 100 --seed 2`), test suite and
  mutation sweeps, `drivers/evidence_audit.py`, owner list, report.

## Earlier (2026-12-23 12:35 UTC)

- **Deep check goes over all texts**: rates by lane so far W 13 %, L 16 %, N 8 % with an error. Run `pages-2` (p001 to p123, done but for one packet; p001 to p062 imported) and run
  `pages-3` (snapshot 12:09 UTC, `handoff/pages-2026-12-23c`): p201 to p252 lane W (rewritten texts), p301 to p368 lane L, p401 to p572 lane N. Running: deep-check-3 (W), deep-check-4 (L); then
  deep-check-5 (N: every p4xx/p5xx without an answer file in `pages-3/web`). Progress: `page_check.py status --run RUN`.
- **Texts**: correction run `wcs-2026-12-23-pa` (207 texts, list `C:/tmp/new/c-pa.txt`), steps `step_c.sh RUN reask|verify|reverify|plan|judged` with the third argument `pages-3/SNAPSHOT-1.jsonl`;
  then runs pb, pc from the list of open description points (`goal_status.py --out`). `wn-2026-12-23-m-r1` (Demre) is written.
- **Points** `points-1`: g07 outstanding, then import with `--also <id8>:location` for every error with a `proposed` point whose finding was closed as owner/no-source, field run `2026-12-23j`.
- **Pictures**: run `served-image-2026-12-23-review7` (check round running; Sanchi ce0db75b by hand).
- **Cards**: run k after the deep check's imports (held ones, twins, trial 2, deep check), plus a shorts-v1 run for the version-3 cards.

## Earlier (2026-12-23 12:05 UTC)

- **Trial sample 2** (100 sites, `trial-2/`): 11 with an error, 17 only unclear; imported into `second/REVIEW.jsonl`.
- **P11, the deep check** (`drivers/second/deep_check.py`, run `pages-2`, packets `handoff/pages-2026-12-23b/pNNN`): readers open at least one page our text does not rest on. First stage: the 1,346
  untouched texts taken from Wikipedia (`ORDER-a.txt`, p001 to p123), workflows deep-check-1/-2. First 187 sites: 25 with an error, 40 only unclear, so the second stage
  covers every other text too (`ORDER-b.txt` = 516 corrected ones, then lanes N and L): new snapshot after the running write, `--origin written` for N and L.
- **Points** (`points-1/`): `drivers/geo/articles_points.py` (coordinates of all language articles), `compare_points.py` (against ours, with the registers of our own database), packets g01 to g10 (567
  sites) and h01, h02 (106 doubtful points with a register entry nearby); answers `points-1/web`, field `proposed`. What is an error goes into field run `2026-12-23j` with the points of the old list.
- **Pictures** (`pictures-1/`): `drivers/images/commons_facts.py` + `facts_packets.py`, 3,875 pictures in 13 packets; the errors go through the picture lane (part A, `drivers/images/PLAYBOOK.md`).
- Then: import with `spot_findings.py --spot … --unclear --open-only`, sentence flow C for the texts, card repair, fields, pictures; trial or spot check; close-out.
- Production write running at this moment: texts k-r1 + l, then cards `card-repair-2026-12-23j`; l-r1 (p4-5008) is judged and waits.

## Earlier (2026-12-23 11:45 UTC)

- **Page check complete**: 4,763 sites read, 382 with an error (443 lines), 282 only unclear (396 lines); all findings imported
  (`pages-1/IMPORTED.txt`). Many "ok" lines rest on the packet's excerpts, not on a second page (report it).
- **Texts**: run `wcs-2026-12-23-g` (132) written. In the write: `wcs-2026-12-23-h` (78) with `wn-2026-12-23-j` (27). In work:
  `wn-...-j-r1` (5 repairs), `wn-...-k` (33: thin texts of h, slips, wrong distances), `wn-...-l` (30: the doubted sentence stood
  on a page and was kept by the sentence check, so the text is written anew), then `wn-...-m` (`C:/tmp/new/m-also.json`: Demre,
  Caesar's Camp Bracknell, Umm el-Jimal, Herxheim; only after h is live). `close_kept.py` is not used for g and h.
- **Fields** `2026-12-23i` (67 sites, 34 values): second check done, one start asked again; then apply, `wd5_wave.sh`, `close_wave.sh`,
  `close_answers.py`. Nine settled starts closed as confirmed. Next run: Arpa-Uzen b801d712 (43.80779, 68.82868 by silkadv.com).
- **Cards** `card-repair-2026-12-23j` (99): written after the texts and fields. Then run k: the 96 held ones, the 29 cards that
  repeat a sentence doubted in the text (`card-twins-1`), and a shorts-v1 run for the version-3 cards.
- **Evidence files**: a second call of `close_answers.py` had erased `fields/evidence/2026-12-22b.txt` (restored from git; the tool
  appends now), and a later id round had rewritten `RESULT.jsonl` (68 quotes copied to `drivers/ids/evidence/confirmed-quotes.txt`).
  `drivers/evidence_audit.py` checks every closing's proof: run it before the end.
- **Owner list**: `drivers/owner_list/build.py` builds (510 sites); section 13 holds doubted points without a printed better one.
- After the last wave: trial sample 2, then card_stats, export, `static_export_check --curated`, spot check 2 (seed 2), report.

## Earlier (2026-12-23 10:00 UTC)

- **Page check (P10, `drivers/second/page_check.py`)**: every page held against pages it does not rest on. Stage 1 (320 random
  sites): 35 with an error, 26 only unclear, so the rate behind the failed spot check is in all sites, and the check goes over all
  4,763 (60 trial sites were read before). Loop: `drivers/second/page_batch.sh` prints the packets of every site whose pages are
  fetched -> fleet of 12 to 14 (`pages-1-packets/pNNN`) -> `page_check.py status` -> import in stages with `spot_findings.py --spot
  $X/pages-1 --run $X/second --unclear --take name site_type --open-only --packets pAAA pBBB` (imported so far: p001-p016).
  The fetch (`page_check.py fetch --shard k/4`, resumable) writes `pages-1/PAGES-k.jsonl`.
- **Repair waves on its findings**: texts `drivers/texts/start_c.sh RUN LIST` then `step_c.sh RUN reask|verify|reverify|plan|judged`,
  `write_texts.sh RUN`, `close_kept.py --run RUN`; fields `drivers/fields/start_run.sh LABEL PREVIOUS`, then the PLAYBOOK; cards after
  the texts they stand on (`repair.py select ...`). Running: `wcs-2026-12-23-f` (63 texts), fields `2026-12-23g`.
- **Written since the last entry**: cards s098 (8), run i (41); texts, fields 23f; all with 0 deviations. Geography check
  (`geo-1`, 843 sites against GeoNames) closed.
- After the last wave: card_stats, export, `static_export_check --curated`, spot check 2 (seed 2), report.

## Earlier (2026-12-23 09:15 UTC)

- **Remarks round (`remarks-1`)**: about 1,300 remarks the fleets' agents had left (`drivers/fleet/PROBLEMS.jsonl`) were never
  collected before; 16 agents checked them against today's pages. New findings: 184 sites (texts 106, cards 65, fields 59);
  imported with `drivers/second/spot_findings.py --open-only` (newest round, with `read_at`). Backup of the review file before
  it: `C:/tmp/new/REVIEW-before-remarks.jsonl`.
- **Texts** `wn-2026-12-23-h1` (112, plan p4-4975..4979), `-r1` (13 repairs), `-r2` (House of Aion); `wcs-2026-12-23-d`
  (Casteddu di Puzzonu: the text describes another site, one sentence stays; its card must be cleared, identity to the owner).
- **Fields** `2026-12-23f` (36 sites, research under way), then second reader, write with `wd5_wave.sh`, close.
- **Cards**: chain `2026-12-23-h1.tsv` writes truth + Machrie; `card-repair-2026-12-23g` accepted (9), `-h` (19) in its page
  check, `wb-shorts-last13` in its web check; after the texts are live a run `-i` for the 21 cards whose text was rewritten,
  and First Pylon (a version-3 card: "the entrance is 113 metres wide" is the whole pylon).
- **Trial sample** `trial-1` (60 random sites without an open point, `drivers/second/spot_setup.sh`): not the formal check.
- Write order: chain h1, texts, fields, cards g, h, last13, i. One writer.

## State 2026-12-23 08:30 UTC

- All 4,823 visible sites are read twice (site review and second look with knowledge check and doubt round). Chains a to f are written,
  0 deviations; the 36 new sites are shown and have cards. Open: 335 cards (all but a few finished and waiting for their write), 12 texts
  (runs `wn-2026-12-23-q15` + `-r1`, being written), 28 fields (run `2026-12-23e`, 11 values to write), the new sites' rebuild and IndexNow.
- **Write chain g** (`drivers/chain/2026-12-23-g.tsv`): fields e, cards `wb-shorts-last7`, cards `card-repair-2026-12-23f` (304 of 304
  accepted). It starts when the text write has printed WRITTEN. After it: `close_wave.sh 2026-12-23e_fields-wd5s-s001`,
  `close_answers.py --run .../2026-12-23e`, then cards `wb-shorts-last13`, `wb-truth-2026-12-23` (six wrong cards of sites without a text,
  contract truth-v1), and card run g (the q15 sites, Trajan's Column, Panathenaic Stadium).
- Held: Gritulu 20f1479a (-6180 is a raw radiocarbon age), Syberg and four more of run 23d (spot check of the values).
- With the owner's yes of 08:10 UTC the finished handoff runs of earlier campaigns are deleted (10.6 GB). C: has 67 to 71 GB free.
- Then: everything closed -> new sites' export and IndexNow -> `goal_status.py draw --n 100 --seed 2` -> spot check 2 -> close-out.

## State 2026-12-23 05:22 UTC

- **Chain a is through** (15 writes, all clean). **Chain b** (`drivers/chain/2026-12-23-b.tsv`, task of 05:06) writes: `text-a` (runs
  `wcs-2026-12-23-a` + `wn-...-q8`), cards 23d, cards 23c, D13 wave 23e, un-retire of the 36 new sites (`drivers/scope/unretire.sh`),
  `text-q9` (`q8-r1`, `q9`, `q9-r1`, `q10`). Left over: `wn-2026-12-23-q10-r1` (1 site, verification packet built).
- **Stale names removed**: 4,342 names of a former item at 291 sites (`stale-names-2026-12-23a-1..3`). `wikidata_name_backfill --apply`
  is for the new sites only and must run BEFORE `stale_names.py plan --listed` (it would put removed names back).
- **P9, the knowledge check** (`second_look.py build --own`): pilot on the 100 spot sites found 20 with an error and 23 doubts.
  Running: `own-a` (4,335 pages, 174 packets) and `second-e` (P8's last 1,087 pages, 91 packets). Then: `import` both, build `own-b`
  (the pages chain b writes, and the new sites) on a fresh snapshot, `doubts` -> `build --own --doubted` (the doubt round),
  `merge` (one row per site against the live page), and only then the repair runs: texts `wcs-2026-12-23-b` (redo read, findings,
  ONLY), cards `card-repair-2026-12-23e`, fields `2026-12-23d`, names (`other_names.py` build, check, import; `stale_names.py plan
  --listed`), places and identities by hand, pictures review6.
- Spot check 1 is recorded per site in `SPOTCHECK.json` / `SPOTCHECK-1.json` (raw: 22 error, 40 unclear, 38 ok).
- Picture stages 03 and 04 are closed (93 no-source) and pruned; thumbnails built.

## State 2026-12-23 04:45 UTC

- **Spot check 1 (seed 1) failed**: 18 to 20 of 100 sites with an error (allowed 3), read on the web by ten fresh agents. Files
  `final-2026-12-21/spot-1/` (`web/*.jsonl` holds every finding with its page). How the next one counts: `GOAL_2026-12-21.md`, 0.4.
- **Change of plan, P8 "second look"** (`drivers/second/second_look.py`, run `final-2026-12-21/second`): every page is held against
  the articles of its Wikidata item in other languages; the errors came from the single English article. Part A (1,687 sites) is
  imported: 471 + 21 sites with a finding. Part B (about 1,800) runs in portions as the articles arrive (`fetch`, then
  `build --ready --after second-pilot second-a second-b ...`). `goal_status.py` counts its findings (`second/REVIEW.jsonl`); the
  spot check's own errors are in it too (`spot_findings.py`).
- **Repairs of its findings**: texts `wcs-2026-12-23-a` (flow C, packets with `packets.py pages --second`), then `-b`; cards
  `card-repair-2026-12-23d` (75 without a text finding), then `e` (the others, after their text is written); periods, places and
  types as fields run `2026-12-23d` (`open_fields.py ... --review second/REVIEW.jsonl`) after the chain's field waves.
- **Names of a former item**: 290 sites still list 4,329 names of a Wikidata item they no longer have. `drivers/names/stale_names.py`
  (plan, rehearse, apply, verify; journalled, reversible) runs once after the last item write, then `wikidata_name_backfill --apply`.
- **Write chain** `drivers/chain/chain.sh drivers/chain/2026-12-23-a.tsv` from 04:46 UTC: 15 prepared writes, logs in
  `drivers/chain/logs/`. After it: D13 wave `2026-12-23e`, closings, cards, un-retire of the new sites.
- 3c1e886f Cherneliv-Ruskyi, 561ba9a0 Leptis lighthouse and 2bb3d2fe Kudaro need new texts first (disputed), then their cards.

## State 2026-12-23 03:25 UTC

- 166 of 4,788 visible sites open (02:41 UTC): 151 pictures (98 in stage s03, 36 in s04, 17 others), 15 others.
- **Writes from 04:45 UTC, in this order** (nothing of it is written yet):
  1. `insert_wave.sh output/remediation/import_hero/insert-2026-12-23-new37b` (Pella), then `pipeline.wiki_thumbs`;
  2. `write_names.sh 2026-12-23d`, `write_names.sh 2026-12-23e` (Alagonia); 3. `write_ids.sh 2026-12-23d` (6 sites);
  4. `wd5_wave.sh 2026-12-22c .../2026-12-22b wd5s`, `wd5_wave.sh 2026-12-23b .../2026-12-23b wd5s`, then the points of run
     `2026-12-23c` (9 confirmed, 2 at a second look); 5. `write_texts.sh wn-2026-12-23-q6`;
  6. `write_chunk.sh` for `served-image-2026-12-23-review3b` and `-review5` (chunk-001 each);
  7. scope wave `scope-window-2026-12-23a` (Huéscar, confirmed twice); 8. `site-type-merge-2026-12-23-s001` (21 cells of the new
     sites, before their un-retire); 9. cards `card-repair-2026-12-23c`, `wb-shorts-last7-2026-12-23`;
  10. un-retire of the new sites (`scope_unretire.py`, playbook `d57-insert` F2), exports, their review, their cards;
  11. a D13 wave of the 23 places asked again (round r3).
- **D13 again**: 34 places both readers agreed on had fallen over their name (an item whose only label is a register's
  descriptor). `retarget.check_target` now takes the name the source page gives; round r3 of the re-check runs.
- **Points**: `points.py` and `grids.py` read Gauss-Krueger pairs, minutes and seconds without their sign, `N.`, decimal commas
  in seconds. `drivers/ids/identity-links.jsonl` holds 7 records whose own item a reader named: one more ids round after D13.
- **Owner list**: `drivers/owner_list/build.py` with `DECIDE.md` and `REMARKS.md` (German); build it after the last closing.

## State 2026-12-23 02:27 UTC

- `goal_status.py` 02:03: 195 of 4,788 visible sites open (96 % finished); since then 58 points closed by hand
  (`drivers/close_hand.py`, evidence in `drivers/{ids,texts,cards}/evidence/2026-12-23-*.txt`). What is left is almost
  only pictures: 98 sites in stage s03 (download runs), 36 in s04 (search next).
- **Prepared for the writes from 04:45 UTC, in this order**: Pella's picture `import_hero/insert-2026-12-23-new37b`
  (`insert_wave.sh`), names wave `2026-12-23d` (2 names planned; Alagonia waits for its re-check r7, then wave `...e`),
  ids wave (Tsitsamuri placed by hand, `write_ids.sh 2026-12-23d`), fields `wd5_wave.sh 2026-12-22c <run 2026-12-22b> wd5s`
  (two sunken sites) and `2026-12-23b` (two source links), text `wn-2026-12-23-q6` (Rubha an Dùnain, p4-4897), pictures
  `served-image-2026-12-23-review3b` and `-review5` (chunk-001 each), cards `card-repair-2026-12-23c` (Davidson Center) and
  `wb-shorts-last7-2026-12-23` (after verify and judge).
- **New sites**: 35 of 37 have a picture; Pella follows, Watson Brake has none on Commons. Then un-retire (playbook
  `d57-insert`, phase F), site review of the 37 with Alarcos 98377ef7 and Acumincum a3a38d98, their cards (phase H).
- **Owner list additions**: Hound Tor (its remains are the record Hundatorra), Pellana, Caer Caradoc, Al Thumamah, six
  roads and walls whose point is no one point, 13 cards that stay (nothing proven wrong, D47), Huéscar (start 1201: in scope?).
- A stray: a refused `insert-claims` for `insert-2026-12-23-d57` let the next steps fetch about 200 pictures of shown
  sites into the offsite tree (02:49 to 02:56 local time); no row names them, they are harmless.
- No writes 02:10 to 04:45 UTC. Drill valid until 23:00 UTC on 23 December.

## State 2026-12-22 22:20 UTC

- `goal_status.py` 22:16: 1,458 of 4,788 visible sites open (70 % finished). Open points: picture 1,121,
  description 504, card 315, location 112, name 87, period 69, identity 68, source_url 34, site_type 30.
- D166 (owner, 20:50 UTC): no weekly cap any more; the sparing way of working of D165 stays.
- Written today with 0 deviations: merges `2026-12-22m` (34), scope wave `2026-12-22w` (13 retired, 24 kept),
  pictures `served-image-2026-12-22-review2` (62 sites), card run `card-repair-2026-12-22b` (401), flow C
  `wcl-2026-12-22b`, texts q1; `wn-2026-12-22-q2e` with `-r1` is being written (plans p4-4866 to 4869).
- Texts: `wn-2026-12-22-q2` (p4-4870 to 4882) judged and built, `-q2-r1` (p4-4883, 4884) at its judge; then a last
  repair `-r2` of what the judges left out, then `write_texts.sh wn-2026-12-22-q2 wn-2026-12-22-q2-r1`. 93 sites
  stayed without a text because their packet held too little (`C:/tmp/reopen-2026-12-21/q3-empty.txt`): run q3 with
  one search a site, what stays empty then closes as `no-source`.
- Fields: run `fields/wd5s/2026-12-22b` (211 sites, packets by `drivers/fields/ask_packets.py`), first answers run.
- Names: `names-web-2026-12-22` exported (84 sites), pages in `names-2026-12-22/REFS.jsonl`; three sites
  (04c8399c, cf6f7651, fe252099) need `export-moved`.
- Pictures: stage s01 search and stage s02 download run; the picture questions go through `drivers/images/sheets.py`
  (contact sheets). 48 sites lost a wrong picture and need stage s03.
- Owner list so far: 113 records whose place D13 could not decide (all their points closed as `owner`), 12 scope cases,
  31 picture points.
- Next: card repair run 3 for the sites whose text, identity or merge changed; new sites (37) pictures and phase F;
  drill again after 23:00 UTC; no writes 02:10 to 04:45 UTC.

## 2026-12-22 19:30 UTC (packets: the cheapest way so far)

- **Packets (D165)**: one file per batch holds the questions, the rules once and the page texts we fetched before; the agent
  reads it once, writes all answers, checks, records. `drivers/texts/packets.py` (write, verify, judge of lane WN),
  `drivers/fields/adv_packets.py` (second check of field values), `drivers/ids/packets.py` (item and article). A new text
  costs about 36 instead of 90 thousand units to write. Same contracts, same machine checks at the import.
- **Written today since 17:10, 0 deviations**: texts a1 (189), b1+p4+a1-r1 (81), p4-r1 (34), b1-r1 (32), pictures review1b (94),
  D13 waves b and c (117), merge of 31 duplicates, cards c1 (141), card repair (843 accepted, steps s056 onward running), then
  c3 (182) and c2 (181): both samples FAILED the 1-in-6 gate, so the judge read all 363 cards; the contradicted, disputed and unproven ones were not written.
- **Card lane rule**: never plan a card step while a text write runs (s055 was refused and closed with
  `teaser.py close-reverted --step 55`; the close now accepts a never-applied step whose rows another lane moved).
- **Running**: texts q1 (728 sites, run `wn-2026-12-22-q1`, stage w), fields second check (`fields-wd5s-2026-12-22-adv-r0`, 20
  packets), picture search stage 02 (808 sites, `--no-text-search --keep 6`) beside stage 01.
- **Next**: q1 verify, repair, judge, write; fields import, spot check, `wd5_wave.sh`; ids round r2 (284 sites,
  `handoff/ids-web-r2x`), then text run q2 for the sites that become free (156 now, moved D13 sites, ids results); second card
  repair run; pictures C7 to C15 for both stages; 2 retirements of D13; 113 disputed identities to the owner list.
- **Quota**: 33 % at 19:15 UTC (estimate, see 15:35). Goal status 19:06 UTC: 2,997 of 4,835 sites open.

## 2026-12-22 17:10 UTC (economy mode measured, first text and picture waves)

- **Economy mode works**: a field answer costs 61 instead of 194 thousand weighted units, D13 104 instead of
  258, a new text 90 instead of 280, a card's web check 120 to 140. Used since the new login: 194 M of all
  sessions, about 17.6 % of a week (estimate; the owner was asked for `/usage`). Cap 50 % = 550 M, brake at 500 M.
- **Written, 0 deviations**: texts C (121 sites, batches 4800-4806), m1 (7, 4807), the first 28 texts of the 37
  new sites (4808-4809), 10 repaired ones (r1, 4810, running); pictures review1 (67 sites: 13 replaced, 54
  removed). Closed in the ledger: 126 descriptions, 482 pictures.
- `drivers/texts/write_texts.sh RUN...` does a whole text write end to end.
- **Card judge by sample (D165)**: `teaser/run.py judge-sample --run R --decision D165 --seed N` after
  `judge-export`; only the drawn batches are answered. A failed sample has the judge read every card.
- Commons "too busy" is now retried inside the client (`served_image/commons.py`); search of stage 01 runs.
- Disk: shadow copies again; run folders older than 20 December are being compressed (NTFS, lossless,
  `C:/tmp/reopen-2026-12-21/squeeze.sh`), nothing is deleted.
- Running: fields-e, cards-c2-e, cards-c3-rest, d13-e (last batch), texts a1-v, p4-w, b1-w, ids-pilot, judges-1.
- Next: a1 build, repair, judge, write; c1 write after its sample; fields import and re-check of changed values
  only; D13 import and re-check; pictures: 96 single verdicts (`derive-second`), 54 emptied sites and the 37 new
  ones into the next Commons stage.

## 2026-12-22 15:35 UTC

- **D165: stop at 50 % of the weekly limit.** The percentage is not readable by a program; measured on the first login:
  a full week was about 1,100 M weighted token units (output 5, input 1, cache write 2, cache read 0.1), all sessions of
  the laptop together. `C:/tmp/reopen-2026-12-21/meter.py` counts them since 14:46 UTC (background task with the cap 500);
  the owner's `/usage` reading corrects it.
- **Economy mode** is built into `drivers/fleet/brief-fleet.js` (on by default, effort medium, `group` = batches per
  agent). Cost before it, in thousand units: field answer 194, record of D13 258, new text 280 to write, card 395 in all,
  picture 68. The five large fleets were stopped at 15:27 and started again in this mode: fields-e, d13-e, cards-c2-e,
  cards-c3-e, texts-a1-e.
- When the cap is reached: no new fleet, import and write what is answered, report, wait for the owner.

## 2026-12-22 15:10 UTC

- **Stood still from 05:57 to 14:55 UTC**: the weekly usage limit of the account was reached (every agent failed at once),
  then the laptop was restarted. The session goes on under another login. Nothing recorded was lost.
- **Restarted**: page server, guard, disk watcher (wakes below 20 GB), Commons search of stage 01 (`c01b.sh 01`), and
  one fleet per lane over the batches still open (`C:/tmp/reopen-2026-12-21/open.py HANDOFF...` lists them):
  texts-c-judge, texts-m1-v, texts-new37 (4), pictures-A7 (7), cards c1-verify2 (7), c2-verify (22), c3-verify (21),
  d13-r2 (45), texts-a1 (30), fields-3 (83 up to b0120). Not started: fields b0121 to b0184, texts b1 and p4, ids pilot.
- **Remarks of the agents** are kept in `drivers/fleet/PROBLEMS.jsonl` (`collect_problems.py SESSION_DIR`): points that are
  wrong, sites the owner has to choose, weak sources. Read it before the point lane and before the owner list.
- C: 37 GB free (the restart freed 20 GB of shadow copies), RAM 9 GB free with 63 agents.

## 2026-12-22 06:00 UTC

- **Written to production today, 0 deviations each** (drill of the day passed 04:50): the 37 new sites, hidden
  (`d57-2026-11-05_insert-site-s001`); D13 wave `2026-12-22` (10 sites: links, names, aliases; point, type, picture,
  card and text still to follow, lists `waves/2026-12-22/HANDOFF_*.jsonl`); D59 INSERT wave (73 pictures; small copies
  made). `final-2026-12-21/LEDGER.jsonl` holds the closings.
- **Texts**: C `wcl-2026-12-22` built with N=4800 (122 sites), its judge runs (`wf_ca22b727-cba`); then Write, then the
  nine sites of `runs/wn-2026-12-22-p4/AFTER_C.txt` get reasons of their own (their text changes with C). m1 (8 moved
  records, 59 sentences) in verify (`wf_4334090c-f28`); a1 (49 batches) and the 37 new sites (8 batches) in write;
  b1 (16 batches) and p4 (6 batches: Axum, El Paraíso, Easter Island and others whose text never says what the site is)
  exported, no fleet yet. Since 8c517fa a text that does not read as one is replaced whatever its lane.
- **ids**: leads complete (922 sites); pilot `handoff/ids-web-r1` exported (5 batches, 25 sites), no fleet yet.
- **Cards**: c1 in verify2; c2 and c3 in verify. **Fields**: b0002 to b0120 in two fleets; b0121 to b0184 not started.
  **D13**: r2 45 of 87. **Pictures**: A7 35 of 42; part C stage 01 waits for the Commons search.
- **Disk**: proven that Windows' shadow copies take the space (event log `volsnap`), each up to its limit, because the
  WSL disk changes all the time. C: 19 GB. No new fleet below 20 GB, only the next round of started work; stop below 15.

## 2026-12-22 04:30 UTC

- **Web access runs through one page server now** (`web_server.py`, background task; address in
  `cache/web_store/server.json`). `web_store.py read|batch` ask it; without it they do the work themselves.
  Restart it after every change to `web_store.py`, `web_queue.py` or the quote check:
  `exec ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_server.py` in the background, then stop the old one.
  Five Wikimedia queues (API, media, three for cached pages); a host that refused 8 times in a row within 6 h is not
  asked again for a while (Historic England, web.archive.org, Britannica, Cambridge and others).
- **WebSearch** is limited to about 100 calls an hour for the whole session (owner told how to raise it). Every web
  fleet gets the note on scarce searches: what only a search could decide stays unrecorded.
- **Imported**: texts C round r1 (152 sites, 928 sentences, 206 drops), D59 credits B4 and B5 (73 pictures confirmed).
- **Running fleets** (`drivers/fleet/brief-fleet.js`): cards c1 (lane fleet), c2-verify, c3-verify; pictures A7;
  texts-c-v; fields-pilot, fields-1 (b0002-b0060); d13-r2 (87 batches); texts-a1 (49 batches, 244 sites without a text).
- **Prepared, waiting for the write window (04:45 UTC) and the drill**: insert of the 37 sites (`d57-insert/c_steps.sh`),
  D13 wave 2026-12-22 (10 sites, links planned), D59 INSERT wave `insert-2026-12-22-d59` (73 pictures, W0 to W3).
- **Next fleets** when C: is above 20 GB and RAM above 2.5 GB: fields b0061-b0184 (without 70, 93, 116, 139, 162),
  texts B in parts of 80 (`wn-2026-12-22-b1/REPLACE.txt`, 1,211 sites), pictures part C (947 sites), ids pilot.
- **Disk**: C: fell from 61 to 24 GB since the evening; most likely Windows' restore point of 21 December (copies every
  overwritten block of the WSL disk). The owner was told how to clear it. No new wave below 20 GB, stop below 15 GB.

## Earlier (2026-12-22 02:45)

- **All nine tool branches are merged** (last: 9359e00 fields); after them 47bfebf (card canary: a seeded
  hedge is one the description states too) and 4f18c1e (fields: eight Wikidata classes, phase words).
  Whole suite green after the last merge. Left over: worktree `.worktrees/r-fields` and branch
  `wip/d159-base` (both can go).
- **WebSearch is the scarce resource**: about 100 a hour for all agents of the session together
  (`C:/tmp/reopen-2026-12-21/searches.py HOURS` counts them). Every web fleet gets the note "at most one
  search, never 'nothing found' for want of a search"; such questions stay unrecorded and are asked again.
- **P2**: c1 verify 102 of 190 answered (fleets `wf_2ddd965b-740`, `wf_b417bf31-601`); c3 verify 226 asked
  (`wf_c127f5e9-913`); c2 verify exported, 226, no fleet yet (`brief-fleet.js` with
  `cat drivers/cards/briefs/wb-shorts-c2-2026-12-22-{batch}.txt`, 29 batches). After verify:
  `card_step.py RUN` imports and goes on.
- **P3**: flow C round r1 (`wf_0ef865b8-c56`, 90 of 152); flow A `wn-2026-12-22-a1-w` exported (49 batches),
  not asked; flow B prepared, not exported.
- **P4**: D13 pilot answered and re-checked, an independent agent checks it (`drivers/d13/spotcheck/PILOT.json`);
  round r2 exported (87 batches, 431 sites), waits for that. ids: `candidates` is running (270 of 922).
- **P5**: run `fields/wd5s/2026-12-22` built for the 1,125 sites outside D13 (`SITES-2026-12-22-w1.jsonl`),
  1,102 asked in 184 batches (`handoff/fields-wd5s-2026-12-22-r0`); 8 pilot batches run (`wf_4d68e3ca-0b0`).
  The 272 D13 sites follow under a later label.
- **P6**: part A check of 497 main pictures (`wf_99cda031-32b`); part B (128 credits) B1 to B3 running.
- **P7**: plan step-001 accepted by the review (37 sites, 0 refused); phase C after today's drill.
- No production write yet. Backup and drill, then the first write, from about 04:45 UTC.

## Earlier (2026-12-22 00:40)

- **P1 done**: 4,866 of 4,866 sites reviewed (`final-2026-12-21/review/REVIEW.jsonl`, imported,
  pruned). `goal_status.py` at 00:11: open cards 1,813, descriptions 1,638, identity/duplicate/scope
  771, fields 1,360, pictures 1,750, new sites 37; about 1,520 sites are clean in every point. The work
  lists come from `work/sort.py`.
- **Merged into the run branch**: review, d13, cards, images, write (9bfeb70). Open in the builder
  workflow `wf_3f82ae86-66c`: web, fields, ids, texts (each in its fix round). After the last merge: the
  whole `tests/remediation` once in parallel parts, then remove the worktrees `r-*` and
  `wip/d159-base`.
- **P2 running** (script `lane-fleet`): c1 (190 sites) in the web stage `verify`, fleet
  `wf_2ddd965b-740`, 3 web agents; c2 and c3 (229 sites each) in `write`, fleets `wf_98ea8a62-36c` and
  `wf_b04e65b5-d2d`, no web agents: each returns `web-needed` when it reaches its web stage.
- **P4**: D13 pilot exported (`handoff/ident-retarget-web-r1`, 4 batches, 20 sites), not asked yet.
  Playbook `drivers/d13/PLAYBOOK.md`.
- Other-language articles are complete; the Wikimedia budget (at most 3 web agents until `web_store.py`
  is merged) belongs to the c1 stage now, then to the D13 pilot, then Pella (P7, round 5).
- First production write after the new day's backup and drill, about 04:45 UTC.
- Guard: background task `guard2.sh 20 700`; stop it before the final evaluation of the goal.

## Earlier (2026-12-21 23:30)

- The laptop was restarted by accident at 22:37 (nothing lost; all files checked).
- D159 is committed (36f3969, suite 12,575 passed). All builder branches were replayed onto 2e39116; the
  running build workflow is `wf_3f82ae86-66c` (reports of finished builds:
  `C:/tmp/reopen-2026-12-21/build/reports/`). A branch is merged into the run branch as soon as its
  review says good. Merged: `review` (b555a98).
- Fresh sources: Wikipedia cache swapped in (4,732 pages, 798 changed since October; the old one lies in
  `cache/reopen-2026-12-21/wiki_cache-2026-10-08`), Wikidata harvest in
  `fields/reopen-2026-12-21/harvest`; other-language articles for the 1,609 sites without text or date or
  with a thin text (`WAVE1_SITES.jsonl`) are being fetched (one request at a time, until about 00:30).
- P1 runs: `final-2026-12-21/review/` (SNAPSHOT-1 of 23:19, round 1, 406 batches r1-b0001..0406 in
  `handoff-1`). Fleet `wf_386d7c26-977` does 1-203; then 204-406 with the same script and args. After it:
  `run.py import`, `findings`, `goal_status.py status`. No lane write may close a finding that was
  committed before the review answer: writes wait for the import.
- P2: card run `wb-shorts-c1-2026-12-21` in stage check, fleet `wf_5c43b47e-a59`; it stops at the first
  web stage.
- No production write in this campaign yet. Agents that write must not be of type Explore.

## Earlier (2026-12-21 21:35)

- Goal set by the owner, with the yes to the 37 new sites (D164).
- C: 61 GB free (D163 carried out). RAM about 3.6 GB free: WSL holds 12.9 GB.
- Running: agent "D159" (moves every role to Opus 5.6, one local commit); the Wikipedia download into
  `output/remediation/cache/reopen-2026-12-21/wiki_cache` (4,732 pages, one request at a time, 750 done;
  no other Wikimedia access until it ends, about 22:55).
- Next: build phase (specs in `C:/tmp/reopen-2026-12-21/specs/`), then the site review (P1), then the
  card run for the 216 sites whose text is Wikipedia-based (Machu Picchu 4f366f34 among them).
