# WD2 - the served image (O6) and the E3 scope with Oceania (O7)

Lane WD2 of the finishing plan (`output/remediation/FINISH_PLAN_2026-09-26.md`, workstream WD).
Owner decisions of 2026-09-26, binding:

* **O6** "Belegt ersetzen, sonst leeren": a served image that does not show its site is replaced
  only by an image a vision check confirmed; otherwise the site serves no image.
* **O7** "Ja, Ozeanien wie Amerika": Oceania is in scope through 1500 AD, like the Americas (E3).

Every model judgement is an agent answering through `scripts/remediation/opus_handoff.py`;
no pipeline code calls a model. Since the owner's decision of 2026-10-03 the answering agents
are MiniMax ones (`MiniMax-M3.1-Flash-Preview`, stamped
`minimax/MiniMax-M3.1-Flash-Preview (MiniMax Code agent)`); the answers of 2026-09-30 carry
their Sonnet stamp and stay valid. Every production write is journalled
(`remediation_change_log` through `apply_remediation_change()`) by an existing writer, in steps of
at most 100 sites, each accepted with 0 deviations before the next.

All commands run from the repository root with the repo venv (`./.venv/Scripts/python.exe`,
abbreviated `$PY`) and `PYTHONIOENCODING=utf-8`. Output directories under `output/remediation/`
are gitignored.

---

## 1. The E3 rule with Oceania (O7) - code, done

**The one rule.** `pipeline/normalizers/dates.py`: `e3_region(record)` places a row in Oceania
first, then the Americas by the longitude window (-170..-30), then the rest of the world;
`passes_date_cutoff(record)` compares `period_end or period_start` with `E3_CUTOFFS` (Oceania 1500,
Americas 1500, rest 500). A row is Oceania when `country_key(country)` is in `OCEANIA_COUNTRIES`, or
names a state of `OCEANIA_PARTS` and its point lies in one of that state's Pacific boxes.

* `country_key` reads the text after the last comma, trimmed and lower-cased ("Queensland,
  Australia" is `australia`).
* `OCEANIA_COUNTRIES` is the UN M49 region 009 (Australia and New Zealand, Melanesia, Micronesia,
  Polynesia) as names **and** ISO 3166-1 alpha-2 codes, plus the island names Hawaii, Easter Island
  and Rapa Nui.
* `OCEANIA_PARTS` covers the states whose rows carry the state's name or code: Chile/`cl` (Rapa
  Nui), France/`fr` (French Polynesia, New Caledonia, Wallis and Futuna), United Kingdom/`gb`
  (Pitcairn), United States/`us`/`usa`/`united states of america` (Hawaii, Guam and the Northern
  Marianas, American Samoa, Wake). Western New Guinea stays Indonesia's (M49: South-eastern Asia).

**Where it is used** (every caller imports it; nothing re-types it):

| place | how |
|---|---|
| `pipeline/unified_loader.py` | the load-time cutoff for every source (its private pre-O7 copy is gone) |
| `pipeline/lyra/site_identifier.py`, `prospector/resolve.py`, `prospector/extract_radar.py` | pass `country` and `lat` with the date |
| `scripts/remediation/census/tests/t11_scope_window.py` | T11 decides the region with `e3_region` |
| `scripts/remediation/mechanical/lane.py` | `country_key_sql`, `in_oceania_sql`, `outside_e3_window()` render the same lists into SQL (`before_o7=True` keeps the text the applied scope-e4 lane ran with) |
| `scripts/remediation/phase4/plan4.py` | the `scope-pending` flag reads `passes_date_cutoff` |
| `ancient-nerds-map/src/shared/disclaimerContent.ts` | the public scope statement names Oceania |
| `docs/procedures/SITES_DB_REMEDIATION_2026-09.md` (E3), `PROJECT_LESSONS.md` | the statement of the rule |

`api/` and the visibility predicate do not code the date rule: the platform hides a site only by
`scope_status = 'retired'` (`pipeline/utils/public_sites.not_retired()`), which the scope lanes
write. The empire list's comment (`ancient-nerds-map/src/config/empireData.ts`) describes how that
curated list was chosen, not a runtime rule, and is not part of E3.

**How `country` is stored** (read-only, 2026-09-26): the curated rows and `lookup_country`
(Natural Earth's `name`) spell names; `geonames` (101,375 rows) and `dare` (1,478) store ISO codes;
`earth_impacts` (84), `radiocarbon_paleo` (22) and `arachne` (1) store "Region, Country". Hawaii is
stored as `United States`/`US`, Easter Island's eleven curated rows as `Chile`, French Polynesia's
three as `France`.

**Measured on production (read-only, 2026-09-26, `in_oceania_sql()` and `outside_e3_window()`):**

* 45 curated Oceania rows - Australia 30, Chile 11 (Rapa Nui), France 3 (French Polynesia),
  Northern Mariana Islands 1 - all `scope_status` NULL.
* 75 curated rows lie outside the O7 window: 57 retired, 15 `in_scope`, 3 `pending`; **0 with no
  scope decision**. O7 moves no verdict of today's rows.
* scope-e4 retired **no** Oceania site for its date, so there is nothing to reinstate today. The
  scope review (section 2) re-reads every scope-e4 rule-(a) retirement under the O7 rule in every
  wave and plans `retired -> in_scope` for one that O7 carries.

Tests: `tests/pipeline/test_e3_oceania.py`, `tests/remediation/test_mechanical_scope.py`
(`TestTheWindowPredicate`: the rendered SQL evaluated in SQLite equals `not passes_e3_cutoff`,
and `country_key_sql` equals `country_key`), `tests/remediation/test_t11.py`.

**Since D58 (2026-10-24, section 1b) this rule is history:** `passes_date_cutoff` is the label
rule, and the E3/O7 rule above keeps its own name, `passes_e3_cutoff`.

---

## 1b. The label rule (owner decision D58, 2026-10-24) - code, done

**D58:** "Only the medieval Old World of Europe, Byzantium and the Vikings is out; non-European sites
of 500-1500 stay in; the sites retired under the numeric cut come back through the scope lane,
journalled. L'Anse aux Meadows stays out (Viking subject). D20 uses this window." The owner's rule
was always a label (`project-medieval-scope-rule`: Angkor, Great Zimbabwe, Aksum/Lalibela, Ife/Benin,
Nara/Heian, the Islamic Golden Age and Easter Island stay); D58 makes the curated database follow it.
E3/O7 above stays the documented history: the applied scope-e4 and scope-review lanes ran with it.

**The rule in machine form** (`pipeline/normalizers/dates.py`):

| function | what it answers |
|---|---|
| `scope_region(record)` | `Oceania` (as O7), then `Americas` (the longitude window), then `medieval Old World` (by country), then `rest of world` (by a **recognised** country, `in_rest_of_world`), else `Old World, country unknown` - a point without a country **or with a country no list recognises** (a county, a region, an exonym, a spelling no list carries): 500 AD, as E3 placed it, so only a recognised country outside Europe and Byzantium earns 1500 AD; `None` without a longitude |
| `LABEL_CUTOFFS` | Oceania 1500, Americas 1500, Old World with no or an unrecognised country 500, **medieval Old World 500**, **rest of world 1500** |
| `passes_date_cutoff(record)` | the region half of the label rule (the window: Phase 4's `scope-pending` flag, D20, the un-retire); no date or no longitude: included |
| `label_scope(record, qids)` | the whole rule for a path that admits a record **without** a scope verdict: `out_of_scope` for a Viking item or a date past the window, `label_borderline` for a borderline record or one the open question on Islamic Europe holds (`label_open_question`; held: only a verdict on its subject - or the owner's answer - may admit it), else `in_scope`. Phase 4's `scope-pending` flag (`phase4/plan4.py`) holds every record that is not `in_scope`. The loader keeps only `in_scope` (a borderline record is skipped and counted as held, as E3's 500 AD skipped it), Lyra's auto-promotion leaves a borderline contribution to the founder and never promotes an `out_of_scope` one, the Prospector writes the answer as the proposal's `scope_verdict` (an `out_of_scope` one gets status `out_of_scope`; a `label_borderline` one stays in the review queue under that verdict) |
| `passes_e3_cutoff(record)` | the E3/O7 rule under its own name (T11's census, the scope review's O7 reinstatement) |
| `label_borderline(record)` | dated after 500 and through 1500 in a `LABEL_BORDERLINE_COUNTRIES` country: the window keeps it, the label decides |
| `label_open_question(record)` | dated after 500 and through 1500 in the medieval Old World in Spain, Portugal or Malta (`ISLAMIC_EUROPE_COUNTRIES`) or on Sicily (`ISLAMIC_EUROPE_PARTS`, a box of Italy): Islamic Europe, which the review of 2026-10-24 held as an open question. Decided by X13 (below): the window keeps it at 500 AD and the D20 lane asks and retires it like any European site; the function still holds such a record on the paths that admit without a verdict (`label_scope`) and the un-retire still skips it, so nothing comes in or back on it |
| `in_rest_of_world(country, lat, lon)` | the country is one of `REST_OF_WORLD_COUNTRIES` (every state and territory of Asia, Africa, the Americas and Antarctica under the names `lookup_country` and `NAME_TO_ISO` give them, with their ISO codes; the borderline countries among them), or the point lies in a `NON_EUROPEAN_PARTS` box of the medieval Old World state it names |
| `VIKING_SUBJECT_QIDS` | `Q189113` L'Anse aux Meadows: out by its subject wherever it lies. Asked through `label_scope` by the loader (`raw_data.wikidata_id` / `wikidata`), Lyra's promotion (`user_contributions.wikidata_id`) and the Prospector (the resolved item, the radar contribution's item); `POST /api/proposals/{id}/approve` answers 422 for it; the un-retire skips it (`viking-subject`); the D57 insert lane (`insert_site/candidates.py`, branch `closeout/insert-lane`) pins it in `EXCLUSIONS` |

**The region definition** (exact, machine-checkable; every name compared as `country_key` reads it,
the ISO alpha-2 codes listed beside the names as for Oceania):

* **Medieval Old World = Europe + Byzantium** (`MEDIEVAL_OLD_WORLD_COUNTRIES`): the UN M49 region 150
  (Eastern, Northern, Southern, Western Europe) - with the four UK nations the curated rows carry,
  Kosovo, the names `country_lookup.lookup_country` gives (Natural Earth: "Republic of Serbia",
  "Aland", "Vatican") and the sea names of curated points off a European coast ("Baltic Sea", "North
  Sea") - plus **Cyprus** (Byzantine 395-1191, then the Lusignans' Crusader kingdom and Venice:
  medieval Old World throughout, so the region decides; with the lookup's "Northern Cyprus", the two
  Sovereign Base Areas and "Cyprus No Mans Area").
* **Taken out again** (`NON_EUROPEAN_PARTS`, boxes by state, edges included): Russia east of the
  Urals (lon >= 60, and Chukotka beyond the antimeridian), the Canary Islands (Spain; the Guanche
  islands, conquered 1402-1496), Reunion and Mayotte (France). The Americas' and Oceania's parts of
  European states (French Guiana, Greenland, French Polynesia) are placed before this test.
* **Borderline** (`LABEL_BORDERLINE_COUNTRIES`, 1500 by the window, the label decides): **Anatolia
  and Thrace (Turkiye)** - Byzantine through 1453 where the empire held them, but from 1071 Seljuk,
  Danishmendid, Artuqid and Armenian (Ani) land and from 1299 Ottoman, so the region cannot decide it
  (review of 2026-10-24: the first build put Turkiye in the medieval Old World "whatever the
  dynasty", which kept Ani and the Seljuk caravanserais out while an Armenian church in Armenia
  stayed); the Levant
  (Syria, Lebanon, Israel, Palestine, Jordan: Byzantine until 636-640, the Crusader states 1099-1291),
  Egypt and Byzantine Africa (Libya, Tunisia, Algeria: Byzantine until 641 and 698), the Caucasus
  (Georgia, Armenia, Azerbaijan: Christian kingdoms under Byzantine influence, not the empire) and
  Greenland (the Norse settlements of 985-1450). The D20 question (`identity/scope_judge.py`, prompt
  `scope-window-v2`) asks such a site whether its subject is Byzantine, Crusader or Norse
  (`MEDIEVAL_SUBJECT`, retired after the adversarial re-check) - an Umayyad, Abbasid, Fatimid,
  Ayyubid, Mamluk, Seljuk, Danishmendid, Artuqid, Ottoman, Armenian, Georgian, Thule or Inuit site
  stays.
* **Open owner question (region-only today):** Russia's North Caucasus (Dagestan's Derbent - Sasanian,
  then Arab -, Alania, the Khazar sites) is European Russia by M49 and therefore the medieval Old
  World at 500 AD; making it borderline needs a box or a list of republics the rows do not carry
  (`country` says "Russia"). Measured 2026-10-24: no curated row of the North Caucasus is dated
  500-1500, so the choice moves nothing today.
* **Islamic and Byzantine Europe - decided (X13, 2026-10-24; in the D20 lane since 2026-11-11):**
  al-Andalus (711-1492: the Umayyad emirate and caliphate, the taifas, the Almoravids, Almohads and
  Nasrids), the Emirate of Sicily (831-1091) and Arab Malta (870-1091). The rule's own examples of
  what stays name "the Islamic Golden Age" among the non-European Old World, but these lands are
  Europe, so the region cuts their sites at 500 AD; the review of 2026-10-24 held them as an open
  owner question. Orchestrator decision X13 (`MASTER_PLAN.md`; O15 of 2026-11-10 builds it in
  before the first D20 round) reads them as medieval Europe under D58: **they stay out, and the
  scope-window lane treats them as outside the label window.** The D20 population asks such a site
  like every other European site past 500 AD (`scope_window.build` holds nothing out; the count
  `held_label_open_question` is gone) and `scope_judge.build` writes an OUT_OF_WINDOW answer the
  re-check confirmed (the skip `label-open-question` is gone from that lane). Shown and undecided on
  2026-11-11 (read-only): Ruins of Talamanca (Spain 860), Huéscar (Spain 1201), Ponferrada (Spain
  1001, the Templar castle), Ponte de Rubiães (Portugal 1100) and Villaggio Bizantino (Sicily 550);
  Castle of Cola (Portugal) is dated -1900 since the period re-research and is inside the window.
  **Unchanged outside the D20 lane:** `dates.label_open_question` still holds such a record on the
  paths that admit without a verdict (`label_scope`: the loader skips it, Lyra leaves it to the
  founder, the Prospector files it `label_borderline`) and the un-retire still skips it
  `label-open-question`. None of them admits or brings back such a site, so X13 holds there too;
  an X13 reading of `label_scope` would answer `out_of_scope` instead of holding, which is a change
  to `pipeline/` (deployed) that no decision has asked for.
* **The rest of the world, positively** (`REST_OF_WORLD_COUNTRIES`, review of 2026-10-24): Asia
  (Asian Russia, Central Asia, Iran, Iraq, the Arabian Peninsula included), Africa (Morocco and
  sub-Saharan Africa), the Americas and Antarctica, by every name `lookup_country` (Natural Earth's
  `name` in `data/boundaries/countries.geojson`) and `NAME_TO_ISO` give, and their ISO codes:
  1500 AD. **A country no list recognises keeps 500 AD** (`Old World, country unknown`): the first
  build gave every unlisted country the rest of the world's 1500, so the lookup's own "Republic of
  Serbia" let Studenica (1190) in, and production's 596k rows with county, region or exonym values
  ("aberdeenshire", "crete", "italien", "republik türkei") would have read as 1500. Now an unknown
  spelling can only hold a site, never admit one; a non-European spelling that should earn 1500 is
  added to the list. `tests/pipeline/test_scope_label_rule.py` runs every feature of
  `countries.geojson` through the rule against its UN region (M49 Europe and Cyprus typed in the
  test), so a missing European spelling fails CI. All 95 distinct `country` values of the curated
  rows are recognised (read-only, 2026-10-24).

**The SQL** (`scripts/remediation/mechanical/lane.py`, rendered from the same lists, never re-typed):
`outside_label_window(prefix)` (= `not passes_date_cutoff`), `label_borderline_sql(prefix)`,
`label_open_question_sql(prefix)`, `in_medieval_old_world_sql(prefix)`,
`in_rest_of_world_sql(prefix)`, `label_cutoff_sql(prefix)` (1500 for Oceania, the Americas'
window and a recognised rest-of-world country, `ELSE` 500: the medieval Old World and a missing or
unrecognised country) and the residual
`UNDECIDED_OUTSIDE_LABEL_WINDOW`. `outside_e3_window()` keeps the E3/O7 text: the delivered scope-e4
and scope-review plans render it. Where the window is computed now: the identity export
(`identity/export.py`: `outside_window`, `label_borderline`, `label_open_question`), the D20
population (`identity/scope_window.py`, groups `outside_window`, `label_borderline`, `pending`,
`hadrians_wall_path`; a `label_open_question` row is asked like any other since X13, and the
footpath's group is empty once a wave has retired it), the D20 question and its calibration pool (`scope_judge.cutoff_of`,
`calibration.select_scope`), the scope-window lane's residual and read-back
(`identity_lanes.scope_window_lane`) and the un-retire (section 2.2).

**Measured on production (read-only, 2026-10-24):** shown curated rows outside the window 83 under
E3 -> **68** under D58 (52 of them with no scope decision); the 15 the label rule keeps: Aihole,
Arvalem Caves, Bars-Hot, Bhairavakona Waterfalls, Dungur Palace, Keno Daas Rock Carvings (pending),
Lalibela, Mughal Minar, Nimrod Fortress, Pyongyang Castle, Taq Kasra, The Hwangnyongsa Belt, Tichit,
Undavalli Caves, Waithali. Label-borderline shown rows: 2 (Nimrod Fortress, Syria 1227; Comer's
Midden, Greenland 1301). Re-measured after Turkiye became borderline (same day): unchanged - no shown
curated row of Turkiye is dated 500-1500; three **retired** ones are (Dara Fortress 750, Cem Kalesi
900, Belenkeslik Castle 1100), which the un-retire now skips `label-borderline` instead of
`outside-label-window`. Open proposals: none borderline; the one Viking item is L'Anse aux Meadows
(`site_proposals` `01e29c6e-45b2-4f08-a67d-946d45aa3580`, status `new`, `scope_verdict` `in_scope`
written before D58 - see "The existing L'Anse proposal" below).

**The existing L'Anse proposal.** The Prospector re-derives `scope_verdict` and the status of an open
proposal whenever a run meets the name again, so the next mention files it `out_of_scope`; until
then the founder closes it in the review queue (reject, note "D58: Viking subject"), the reviewed
step for one row. Its approval is refused (422) either way.

**Paths that ask no verdict hold a borderline record** (review of 2026-10-24): under E3 a Crusader
castle in Syria (1142) or a Norse farm in Greenland (1100) stopped at 500 AD in the loader, at
Lyra's auto-promotion and in the Prospector; under the region half of D58 alone they would pass
and nothing would ask their subject. `label_scope` keeps them out of the loader, leaves them to the
founder at promotion and files them `label_borderline` in the Prospector. The proposals review UI
does not show `scope_verdict` (it never did); a founder approving such a proposal decides the
subject - an open UI question, not a design change made here.

The public statement of the rule is `ancient-nerds-map/src/shared/disclaimerContent.ts` ("Dating &
Chronology").

Tests: `tests/pipeline/test_scope_label_rule.py` (the regions, the edges, the lists, the cutoffs,
the borderline, Islamic Europe, `label_scope`, every `countries.geojson` feature by its UN
region), `tests/remediation/test_scope_unretire.py` (`TestTheLabelWindowInSql`:
the rendered SQL evaluated in SQLite equals the Python rule row for row),
`tests/pipeline/test_loader_scope_rule.py`, `tests/pipeline/test_radar_auto_promote.py` and
`tests/pipeline/test_prospector_scope_rule.py` (the doors without a verdict, the approval's 422).

**A D20 site whose entry moved since its question (`export-moved`).** The scope-window plan writes a
decision only on the entry it judged (name, type, country, point, period, scope status and reason);
a site another lane changed in between is skipped `entry-moved`, with nothing written; the skip row
says when the plan read production (`read_at`, the database's clock). Such a site is asked again,
not left to the owner list:

```bash
PY=./.venv/Scripts/python.exe; I=scripts/remediation/identity
$PY $I/export.py && $PY $I/scope_window.py     # a discovery read after the plan that skipped the site (the other
                                               # identity lanes read EXPORT.jsonl too: only when none has a round open)
$PY $I/run.py --lane scope-window export-moved --stage scope-window-web --handoff DIR
#   brief, answer, validate, import as for any round; export-reask for a held answer
$PY $I/run.py --lane scope-window export --stage scope-window-recheck --handoff DIR2        # a site never re-checked
$PY $I/run.py --lane scope-window export-moved --stage scope-window-recheck --handoff DIR3  # a site re-checked before
$PY $I/run.py --lane scope-window result
$PY $I/run.py --lane scope-window wave --wave W2     # a new label; then plan and the lane's gates as ever
```

* The web command asks every site a wave's `SKIPPED.jsonl` lists as `entry-moved` and no imported
  round asked again for that wave, on its entry as the discovery holds it now; the prompt is the
  plain question (the earlier answer judged another entry). It prints `left_population`: skipped
  sites the discovery no longer lists (retired by another lane, or back inside the window with no
  decision open), which are not asked. It refuses (`REFUSED: ... build the discovery again first`)
  a discovery that was not read after the plan that found the move (the export's `exported_at`
  against the skip's `read_at`): building the discovery again always clears that refusal. It
  answers `no decided site is to be asked again` when nothing is open.
* Whether the entry still differs from the one asked is not tested. A site whose move was undone
  since (the other lane's write rolled back) reads as it was asked and is asked again like the
  others: its wave is past, and only an imported moved round opens it for a new one.
* While the moved web round is exported and not imported, the answer that stands is the earlier
  one, about the earlier entry: a `plan` of the wave that skipped the site made again (it has no
  `APPLY.sql`) compares production with that entry (`rounds.judged_contexts`) and skips the site
  `entry-moved` again. It never writes the earlier answer onto the entry the new round asks about.
* A re-check answered before the web answer it would stand for confirms nothing
  (`scope_judge.precedes`): the site is `waiting-for-recheck` in `result`, the plan refuses it, and
  the re-check command asks it again with the new proposal.
* Once the moved round is imported, the wave that skipped the site no longer holds it
  (`rounds.asked_again`, `waves.planned_sites`): the next `wave` takes it when its new answer is
  kept or confirmed, and its skip row leaves `OWNER_LIST.jsonl` (`WAVE_SKIPS.jsonl` keeps it).
* A moved round uses up none of a stage's two re-ask rounds; a held answer of a moved round is asked
  by `export-reask` only while one of the two is left.
* `scope_window.py` builds the discovery also after a wave retired Hadrian's Wall Path (the export
  shows no retired site; the footpath's group is then empty).

Tests: `tests/remediation/test_identity_b_scope.py` (`TestAnEntryThatMoved`, the re-check that
precedes), `test_identity_b_rounds.py` (the moved round, the context a decision judged),
`test_identity_b_files.py` (a released site, a skip row kept whole), `test_identity_b_run.py` (the
whole path through the command line, a plan made again before the import, a move that was undone).

**The corrected starts of D20 (`period_fix.py wave --d20`).** D20: "a wrong period is corrected
(sourced)". The scope-window `plan` writes `<run>/scope-window/waves/<W>/PERIOD_WRONG.jsonl`: every
site a `PERIOD_WRONG` answer keeps on a sourced start other than the stored one, with the answer's
found quotes, its reasoning, its agent (`answered_by`), its model stamp, when it was answered and
whether it was asked the label question (`label_borderline`). The period lane
(`mechanical/period_fix.py`, rule `d20-sourced`) writes those starts **after** the scope wave is
applied and accepted - the scope wave's premise is the stored period, so a start written before it
would make that wave refuse:

```bash
PY=./.venv/Scripts/python.exe; M=scripts/remediation/mechanical; A=$M/apply.py
$PY $M/period_fix.py wave --wave PW --no-d113 --d20 <run>/scope-window/waves/<W>/PERIOD_WRONG.jsonl
$PY $M/period_fix.py step --wave PW --step 1     # PLAN.md: read every old -> new start before the write
for s in emit verify rehearse probe-guards apply verify rehearse-rollback; do $PY $A --lane period-fix-PW-s001 --$s || break; done
$PY $M/period_fix.py accept --wave PW --step 1   # 0 deviations; then a card_stats wave (the period is a card input)
```

A gate that exits non-zero ends the sequence: `accept` and the card_stats wave run only after every
gate exited 0 (after an `--apply` that exited 4, 5 or 6 the journal is recounted first, never a
second `--apply`). Each scope wave's `PERIOD_WRONG.jsonl` is one period wave with a label of its
own: `wave` reads one hand-off and a label is planned once.

* `PW` is a wave label the period-fix lane has not used. The journal rows carry the run stamp
  `<PW>_mechanical-period-fix-s001` and, as evidence, the D20 decision row, every found quote of
  the answer and the answer itself (agent, model, reasoning) - never D124's (`--cited` is Eddisbury's
  input and is not fed this file).
* `wave` prints `rule:d20-sourced` and one `skip:<reason>` counter per refusal; the refused sites are
  in `WAVE.json` (`refused`) and keep their stored start: `d20-scope-not-written` (the site is not
  `in_scope` in production: apply the scope wave first), `moved-since-answer` (production no longer
  holds the start the answer judged), `d20-no-quote-states-year` (no found quote states the year
  itself, its century or its millennium as a date - `period_fix.states_date`: the fields lanes'
  gate `fields.answers.states_year`, by a statement the dating extractor reads as a date,
  `fields.dating.acceptable`. `states_year` alone reads every unmarked number as an AD year; here
  "300 metres", "Population 1200" and "Page 450" state none, and an unmarked year counts after a
  date preposition, "built in 1200", "around 900". The year is then the answer's reading, not a
  source's), `d58-window` (the start would leave the
  window, or make the site label-borderline although its answer was not asked the label question;
  where it was asked, the start is written), `period-end-set`, `journal-disagrees`.
* A `PERIOD_WRONG.jsonl` planned by code older than this input lacks the answer's stamp and is
  refused whole (`REFUSED: ... exactly the keys`). The scope `plan` writes the hand-off, so it runs
  on code that has this input: a wave without `APPLY.sql` is planned again and gets the stamp, an
  emitted one is never planned again and its starts are listed for the owner.
* The gate proves that a page the answer quoted states the year as a date. It does not prove that
  the sentence dates the beginning of this site (any found quote of the answer may state it, also
  one that supports only the keep verdict): that is the answer's judgement, and the reader of the
  step's `PLAN.md` checks it before the write - the quote that states the year must date the start
  of this site, not a later phase, a namesake or the modern town.
* Undo is the step's `ROLLBACK.sql`, rehearsed by `--rehearse-rollback` like every step of the lane.
* **Undo order: the period step first, then the scope wave.** The scope wave's `ROLLBACK.sql`
  carries the same guard 5 as its write, over every planned site: the premise
  (`SCOPE_REVIEW_PREMISE_SQL`) holds `period_start`, and a reversal keeps the plan's premise
  (`plan.reversed_records`). Once a D20 start of one of its sites is written, that file refuses
  as a whole - the retirements included - with `planned row(s) no longer hold the premise the plan
  derived its value from`. To undo a scope wave whose starts were written: first the `ROLLBACK.sql`
  of every landed step of the period wave that read its `PERIOD_WRONG.jsonl`, which restores the
  stored starts, then the scope wave's `ROLLBACK.sql`. The cards are not undone from a file (a
  card_stats `ROLLBACK.sql` is void once a period label moved, `card_stats.py`): a new card_stats
  wave recomputes them after the undo.

Tests: `tests/remediation/test_mechanical_period_fix.py` (`TestD20`, `TestLoadD20`, `TestD20Wave`),
`test_identity_b_scope.py` (the hand-off's stamp, the reader on the row as the plan writes it, the
premise in the scope wave's rollback); mutation cases
`scripts/remediation/mechanical/mutation_sweep.py "d20 start:"` (15).

---

## 2. The E3 scope review - entries that are no archaeological site

`scripts/remediation/mechanical/scope_review.py`, the wave lane `scope-review-<wave>`
(`mechanical/lane.py`: `scope_review_lane`, `scope_review_readback`), written by
`mechanical/apply.py` like every mechanical lane.

**The decision** is Opus's, per site, with sources - never a pattern. The agent answers `site` or
`not_a_site` with a kind (`natural_formation`, `modern`, `object`, `legend_or_hoax`), one sentence
and verbatim quotes (prompt `scope-nonsite-v2`). A `not_a_site` **counts** only when its quotes
found word for word on the fetched pages (`opus_audit/quotes.py`) come from at least two websites
(every Wikimedia project - Wikipedia, Wikidata, Commons - and the known copies of Wikipedia -
Wikiwand, DBpedia, WikiZero, Alchetron, en-academic, ... - count as one; production is never
fetched). A counted `not_a_site` becomes `scope_status = 'retired'`, `scope_reason = 'E3: not an
archaeological site (<kind>): <sentence>'`; the found quotes and the agent are the journal row's
evidence. A `site` carries no quotes (`"quotes": []`; `check-answer` refuses one that does) and
writes nothing.

**Rounds.** Round 0 asks the funnel's candidates. Round N (every earlier round imported) asks
again, from the current export and of new agents: every site whose latest answer is an uncounted
`not_a_site` - the same prompt, as the acceptance judges re-ask, at most three asks at one premise
- and every site whose latest answer is a counted `not_a_site` about an entry that has moved since
(WD1 corrects name, type, point, country and dates in parallel; an answer about the old entry says
nothing about the new one). A round with nothing to ask is refused before it writes any file
("round N asks nothing"). The latest answer of a site decides: a moved entry answered `site` in a
later round is not retired. A `not_a_site` still uncounted after three asks stays as it is and is
listed in its `NONSITE_R<n>.jsonl`.

**Who is asked** (the funnel chooses questions, never answers): a shown curated site whose type is
one of `NON_SITE_TYPES` (Natural feature, Geological interest, Magnetic anomaly, Underwater
structures, Impact crater, Elongated skulls, Unknown), whose Wikidata item is an instance of a
natural feature (`NATURAL_CLASSES`: rock formation, mountain, lake, island, ...), that has no
Wikidata item in WD1's harvest, or that is `pending`. Measured read-only in section 5.

**Guards of the plan** (`build_plan`): a site retired since the question is skipped
(`already-retired`); a site whose premise - name, type, point, country, dates - moved since the
answer (WD1 corrects them in parallel) is skipped (`premise-moved`), and the next round asks it
again (runbook step 8); the premise is also the write's guard 5, so the transaction refuses a row
that moved after the plan.
The description is not in the premise: WA/WC rewrite it in parallel, and a new text of the same
entry does not move its scope. Each round renders its prompts from its own snapshot
(`SNAPSHOT_R<n>.jsonl`), so a refreshed export never makes an answered round stale.

**Waves.** A wave is at most 100 sites and a run stamp is applied once, so the plan is written wave
by wave: each wave has its own lane `scope-review-<label>` (label `YYYY-MM-DD[a-z]`), stamp
`<label>_mechanical-scope-review`, and directory `output/remediation/mechanical_scope_review/<label>/`.
`write` plans the first 100 open sites of the current export and refuses an export an earlier wave
was planned from - after a wave lands, export again and the written sites are no longer open.

### 2.1 Runbook

Prerequisites: WD1's harvest at `output/remediation/fields/harvest/` (SITES.jsonl covering every
curated site, `entities/<QID>.json`); the WE link pass (L5: generic or wrong Wikidata items) run
first, so the `wikidata`/`no-item` signals read the corrected items. Run it **after WD1's field
writes** where the order allows: an entry WD1 moves after its answer is asked again (step 8), which
costs a round.

```bash
PY=./.venv/Scripts/python.exe
SR=scripts/remediation/mechanical/scope_review.py
H=output/remediation/handoff/scope-review-2026-09-26

# 1. read production (read-only, one repeatable-read snapshot) -> export/export.jsonl
$PY $SR export
# 2. round 0: every funnel candidate, 12 per batch, into a new handoff
$PY $SR export-round --round 0 --handoff $H-r0
# 3. per batch B (r0-001, r0-002, ...; up to 16 agents at once, each its own batch):
$PY $SR brief --round 0 --batch-id B          # the agent's full instruction; it answers with
                                              # check-answer + opus_handoff.py answer
# 4. every answer recorded, nothing stale or malformed:
$PY scripts/remediation/opus_handoff.py validate --dir $H-r0
# 5. import: fetch every cited page once, check every quote -> NONSITE_R0.jsonl
#    (an answer out of shape stops it, all named, nothing written: delete those answer files
#    from the handoff, have them answered again, validate, import)
$PY $SR import-round --round 0
# 6. the next round N = 1, 2, ...: a fresh export, then the round into its own handoff. It
#    refuses "round N asks nothing" (exit 1, no file written) when no answer is left to ask
#    again - then go to step 7. Otherwise steps 3-5 with --round N, and step 6 with N + 1.
$PY $SR export
$PY $SR export-round --round 1 --handoff $H-r1
# 7. the next wave (<= 100 sites), from a fresh export:
#    PLAN.jsonl, SKIPPED.jsonl, PLAN.md, ROLLBACK.sql, SOURCE.json
$PY $SR export
$PY $SR write --wave 2026-09-26
# 8. after the wave's gates below: if its SKIPPED.jsonl lists `premise-moved` sites, step 6
#    (next round number) asks them again before the next wave; then step 7 with the next label
#    (2026-09-26b, ...) until `write` says "nothing to write".
```

Then the wave goes through the mechanical lane's gates, in this order:

```bash
L=scope-review-2026-09-26               # the wave's lane: scope-review-<the --wave label>
A=scripts/remediation/mechanical/apply.py
$PY $A --lane $L --check-primitive      # the journal primitive and the columns are as expected
$PY $A --lane $L --verify               # read-only read-back before (keep the output)
$PY $A --lane $L --interests            # other writers' interests in the rows
$PY $A --lane $L --emit                 # APPLY.sql, pinned to PLAN.jsonl
$PY $A --lane $L --rehearse             # APPLY.sql with COMMIT -> ROLLBACK against production
$PY $A --lane $L --probe-guards         # each guard refuses its own probe
$PY $A --lane $L --apply                # the write; the read-back must match both ways
$PY $A --lane $L --verify               # read-only read-back after
$PY $A --lane $L --rehearse-rollback    # ROLLBACK.sql, COMMIT -> ROLLBACK, on the landed rows
```

What the gates check: the transaction writes only curated rows, only `scope_status`/`scope_reason`,
only rows that still hold the planned old value **and** the planned premise (guard 5), exactly the
planned number of rows, each with its journal row; the read-back compares plan, journal and data
both ways and prints the scope counts, the O7 residual (curated rows outside the window with no
decision), the retirements as no archaeological site, the Oceania rows retired for their date and
rows with a status but no reason. A wave is accepted when `--apply` reports the read-back clean and
the after-read shows exactly the planned deltas (0 deviations). Then step 8.

**Undo** of a landed wave (after its `--rehearse-rollback` passed): send its pinned `ROLLBACK.sql`
through the project transport, then read back:

```bash
$PY - <<'EOF'
import sys; sys.path[:0] = [".", "scripts/remediation"]
from mechanical import apply as A
from mechanical.lane import resolve_lane
from prod_write import send
lane = resolve_lane("scope-review-2026-09-26"); d = A.lane_dir(lane)
records = A.load_records(d / "PLAN.jsonl")
sql = A.verify_pinned(d / "ROLLBACK.sql", plan_path=d / "PLAN.jsonl",
                      expected=A.rollback_statement(records, lane))
proc = send(sql); print(proc.returncode, proc.stdout, proc.stderr)
EOF
$PY $A --lane scope-review-2026-09-26 --verify
```

The reversal journals under `<stamp>-rollback` and refuses rows that moved since the write.

After the waves: the retired sites leave the static export, sitemap, Qdrant and card draws with the
next WF export (`public_sites.not_retired()`); IndexNow and a push as in WF. The scope waves need
**no card_stats recompute**: they write only `scope_status` and `scope_reason`, and neither is an
input of a card (`mechanical/card_stats.py`, `INPUT_COLUMNS`).

### 2.2 The un-retire (D58, D50 and D57) - `mechanical/scope_unretire.py`, lane `scope-unretire-<wave>`

Three decisions bring retired curated sites back (`retired` -> `in_scope`, a new reason), each wave a
lane of its own (`identity_lanes.scope_unretire_lane`: stamp `<wave>_mechanical-scope-unretire`, test
id `D58/scope-unretire`, directory `output/remediation/mechanical_scope_unretire/<wave>/`, at most 100
sites, a stamp applied once):

* **D58 - only the numeric cut is taken back:** a retirement whose latest `scope_status` journal
  row wrote `retired` **under a numeric-cut stamp** (`identity_lanes.NUMERIC_CUT_STAMPS` =
  `2026-09-23_mechanical-scope-e4`, the only stamp that ever retired a site by E3's 500 AD; read on
  production 2026-10-24) and whose reason is a date retirement (`E3: period_start N ...`) comes back
  when the label rule keeps both the stored date and the year `N` the retirement named
  (`passes_date_cutoff`), and it is not label-borderline, not held by the open question on Islamic
  Europe (`label-open-question`), not a Viking subject and of no type that
  asks the scope review's not-a-site question first (`lane.NON_SITE_TYPES`: skipped
  `not-a-site-question-first` - an un-retired natural feature would be the next round's candidate,
  its URL flipping 410 -> 200 -> 410). A D20 scope-window wave writes the same `E3: period_start N`
  reason for OUT_OF_WINDOW, but under the label window and from the source's year (the stored date
  may lie inside it): such a retirement is skipped `not-the-numeric-cut` and stays. The museums
  scope-e4 retired by the museum rule are pinned with their exhibits (`MUSEUM_EXHIBITS`); one comes
  back when its stored reason still names them, it has a point and its region has the 1500 AD
  cutoff (Oceania, the Americas or a recognised rest-of-world country: never the medieval Old World
  or an unrecognised country). The numeric cut's other retirements - its duplicates and its undated
  natural or modern places (`E3: no date, and ...`) - are listed in SKIPPED.jsonl as
  `not-a-date-retirement`, so every scope-e4 retirement that stands is in PLAN.jsonl or
  SKIPPED.jsonl.
* **D50:** the six retired mystery sites (`lane.D50_DISPUTED_SITES`: Baltic Sea Anomaly, the three
  Bosnian pyramids, Yonaguni Monument, Richat Structure) come back **only** when the description they
  hold is a lane-E dispute enrichment: the journal row that wrote it carries
  `wc4.EVIDENCE_DECISION_ENRICH` and a well-formed adjudicated brief of the site
  (`enrich.dispute_record_problems`), and the enrichment record that run left on the site
  (`raw_data._description_enrichment`, tied to the journal row by its `run`) **kept** a `dispute_a`
  and a `dispute_b` sentence. Kept after the verification, not merely appended (since 2026-11-11,
  owner decision D21: both positions are named): a position the writer gave and a verifier dropped
  is not in the text, and a site whose text kept one position, or neither, waits (`kept no
  dispute_a sentence` in SKIPPED.jsonl; lane E's build writes no such text, SENTENCE_CHECK.md 14.3,
  the gate holds it whatever wrote it). The export reads the record for the plan
  (`EXPORT_DISPUTE_SQL`: run `export` again before a wave, an export of older code has no `record`).
  Until then each is skipped `d50-no-dispute-text`. D50 also says "no card or page asserts the claim":
  a D50 site comes back only **without a card text**, or with one the card lane judged against the
  description the site holds - its teaser provenance (`raw_data._card_provenance`) hashes that card
  and that description (`identity_lanes.card_judged_sql`); until then it is skipped
  `d50-card-not-cleared`. All six have a card (read 2026-10-24; Richat's last journalled write is
  `wb-teaser-card-s009`, the other five have none). Since orchestrator decision O17 (2026-11-10) the
  six cards are **cleared** the D47 way, not rewritten, and no card run asks a retired site: the
  six come back without a card text. The test asks no journal order (until 2026-11-11 it passed any
  card whose latest journal row was later than the dispute text - which the reversal of the clear
  is, with the old card back). The Baltic Sea Anomaly also needs its country emptied (D84, D149) -
  both are "The D50 wave since 2026-11-11" below. The dispute screen and lane E ask the six although they are
  retired (`wc/disputes.py screened`, `wc/cli.py hidden`), so the order is: `disputes.py`
  candidates -> research -> adjudicate -> outputs; `cli.py defect-sites` + the repair run for the
  asserting sentences; `cli.py export --enrich --disputes` and its write; the card lane's step for
  the six cards (`docs/procedures/CARD_DESCRIPTIONS.md`); then the un-retire wave.
* **Once shown, a D50 site stays shown:** the scope review never asks it (`scope_review.candidates`,
  `reasks`) and never retires it on its 2026-09-30 answer (`build_plan` skips `d50-disputed`), the
  D20 population leaves it out (`scope_window.build`) and `scope_judge.build` skips it
  `d50-disputed`; both lanes that retire (`scope-review-<wave>`, `scope-window-<wave>`) carry the
  site invariant `lane.D50_NOT_RETIRED`, which refuses a planned D50 site left `retired` (and any
  site those lanes give a D50 reason - the leg `--probe-guards` corrupts, since a probe cannot plant
  a D50 site into a plan).
* **D57 - a staged insert goes live** (owner decision D143, orchestrator decision O12 of
  2026-11-10; `INSERT_SITES.md` section 6): a curated row the insert lane created hidden - `retired`
  with a reason beginning `D57 staged:` (`public_sites.D57_STAGED_PREFIX`), the retirement in the
  journal - comes back when it holds both:
  * **a checked description**: the text is not blank and its check record or its provenance
    hashes it (`raw_data._description_check` / `_description_provenance`, `desc_sha256` = the
    sha256 of the stored text) - the text a lane wrote and checked, not one edited since. Otherwise
    it is skipped `d57-no-description`;
  * **a confirmed picture**: exactly one live hero row (`is_hero`, not `is_excluded`) and a
    `thumbnail_url` that names that row's file (`/data/images/wiki/<id8>/<filename>`) - what the
    image INSERT lane writes for a picture the image roles judged. Otherwise it is skipped
    `d57-no-picture` (a site that lacks both is listed for its text).

  The new reason begins `D57 new site (owner D143, O12 of 2026-11-10): ` and never with the staged
  prefix: a shown site is no staged one for any lane. No card is asked (O12: the card follows on
  the shown site). A site that ends without text or picture stays hidden and stays in every wave's
  SKIPPED.jsonl - that file is the list O12 asks for. An insert that was undone (`D57 insert undone
  ...`) is no staged site: no class names it, it is not listed. A site whose un-retirement was
  rolled back holds the staged reason again and is planned again once it qualifies.

The guards: guard 3 (old values `retired` and the old reason), guard 5 (the premise: name, type,
point, country, dates, **`md5(description)` and the md5 of the card text** - a D50 text or card
rewritten after the plan is refused), guard 4 (the lane owns `in_scope` only) and a site invariant
inside the transaction (`unretire_violation_sql`): every planned site carries a D58 reason, was
retired by the numeric cut (`numeric_cut_sql`), has a point and a date, lies inside the label
window, is not borderline, holds no Viking item (`viking_subject_sql`) and is of no `NON_SITE_TYPES`
type; or a D58 museum reason, retired by the numeric cut, and is a placed Museum whose region has
the 1500 AD cutoff (`label_cutoff_sql`: an unrecognised country fails it); or a D50 reason and is a D50 site whose description is a dispute enrichment
that kept both positions (`dispute_enriched_sql`: the journal row and the site's enrichment record,
read by position up to `enrich.MAX_APPENDED` sentences), which holds no card text or one the card lane judged against that description (`card_cleared_sql`)
and which, if D84 leaves it without a country (`lane.D84_NO_COUNTRY_SITES`), holds none; or a D57 reason
and is no D50 site, was staged until this write (`staged_before_sql`: the latest journal row of its
`scope_reason` wrote the reason it holds over one beginning `D57 staged:`), holds a checked
description (`description_checked_sql`) and a confirmed picture (`picture_confirmed_sql`). The
rollback is the retirement again: `ROLLBACK.sql` restores `retired` and the old reason (for a D57
site the staged one: the site is hidden and staged again).

Since the D57 class the premise (guard 5, of the write and of its rollback) also holds **the
picture**: `thumbnail_url` and the file names of the site's live hero rows, for a site of any class
(`SCOPE_UNRETIRE_PREMISE_SQL`). A text, a card, a thumbnail or a hero row that moved after the
export is refused: export and plan again (the next wave label). The same holds for the rollback:
once lane WB has written the card of a shown D57 site, or an image lane has moved its hero, this
wave's `ROLLBACK.sql` no longer applies to it (guard 5) and the site leaves through the scope lanes
that retire. The wave applied before the class (`identity_lanes.WAVES_BEFORE_D57`: `2026-10-24`)
keeps the premise and the invariant its committed `APPLY.sql` and `ROLLBACK.sql` were rendered with,
so `--rehearse-rollback` and its rollback still verify.

**The population measured on production (read-only export, 2026-10-24, dry plan
`write --wave 2026-10-24 --out <scratch>`, after the review fixes):** 104 retired curated rows; **9
un-retire now** - D58 dates: Prambanan Temple (850), Preah Palilay (1100), Bhagwan Bharat's Statue
(900), Great Kyz Kala (750), Buddhist Rock Carving in Manglawar (600), Kameishi (600), Gondrani
(700), Sakafune-ishi Ruins (655); D58 museum: Khushuu Tsaidam Museum (Gokturk Orkhon stelae, 8th
century). All nine were retired by scope-e4. Skipped: 6 `d50-no-dispute-text` (the six D50 sites:
no lane-E text yet), 4 `label-borderline` (Fortress of Niha, Lebanon 975; Dara Fortress, Turkiye 750;
Cem Kalesi, Turkiye 900; Belenkeslik Castle, Turkiye 1100), 1 `not-a-site-question-first` (Mount
Livadiyskaya, "Natural feature", Asian Russia 698), 2 `museum-exhibits-out` (Gross Raden, King
Richard III Visitor Centre), 41 `outside-label-window` (European medieval, or past 1500).
Re-measured after the second review (same day, fresh export): the same 9 un-retire and the same
skips, plus **21 `not-a-date-retirement`** - scope-e4's 19 duplicates and its two undated places
(Popping Stone, Mookambika Wildlife Sanctuary Kodachadri) - so all 78 scope-e4 retirements are in
PLAN.jsonl (9) or SKIPPED.jsonl (69); 0 `label-open-question` (no retired site of Islamic Europe
is dated 500-1500). The other retirements (the scope review's non-sites, the 2026-10-01 duplicate
hide) are no decision's and are not listed. The shown rows outside the window (68, 52 undecided)
and the borderline ones (2) are unchanged by the stricter country test: all 95 curated `country`
values are recognised.

**Open: the four retired borderline sites have no lane that asks them.** D20 asks shown sites only,
and the un-retire takes back no borderline site; Niha, Dara, Cem Kalesi and Belenkeslik stay retired
until a scope verdict on their subject (Byzantine or not) is asked of them - an orchestrator/owner
question (a D20 wave over these four, or leave them retired). Mount Livadiyskaya is in the same
state: the scope review asks shown sites only, so its not-a-site question is asked by no lane while
it stays retired (the conservative side: no 410 -> 200 -> 410 churn).

```bash
PY=./.venv/Scripts/python.exe
U=scripts/remediation/mechanical/scope_unretire.py
A=scripts/remediation/mechanical/apply.py
$PY $U export                          # read-only, one repeatable-read snapshot -> export/export.jsonl
$PY $U write --wave 2026-10-24         # PLAN.jsonl, SKIPPED.jsonl, PLAN.md, ROLLBACK.sql, SOURCE.json
L=scope-unretire-2026-10-24
$PY $A --lane $L --check-primitive
$PY $A --lane $L --verify              # read-only read-back before (keep the output)
$PY $A --lane $L --interests
$PY $A --lane $L --emit
$PY $A --lane $L --rehearse
$PY $A --lane $L --probe-guards        # incl. invariant-scope_reason
$PY $A --lane $L --apply
$PY $A --lane $L --verify              # after: the planned deltas, 0 deviations
$PY $A --lane $L --rehearse-rollback
# the D50 wave, once lane E wrote the six texts: a fresh export, the next label
$PY $U export && $PY $U write --wave 2026-10-24b
# a D57 wave, once lane WN and the image INSERT lane wrote text and picture of the staged sites:
# a fresh export, a new label (a date, or a date and one letter), then the same nine steps
$PY $U export && $PY $U write --wave 2026-11-12
```

`write` prints the counters (`d57_staged`, `skipped_d57-no-description`, `skipped_d57-no-picture`
beside the D58/D50 ones) and plans every class the export allows: read `PLAN.md` before `--emit`,
a wave meant for the D57 sites must hold no site of another class.

The read-back prints the scope counts, the D58 residual, the date retirements the label window keeps
and the borderline ones, the D50 sites shown, those shown **without** a dispute text and those shown
with a card **not judged against** their dispute text (both always 0), the D57 sites still staged,
those shown by the un-retire and those shown **without** a checked description or a confirmed
picture (both 0 after the wave; a later hand edit of a text or a moved hero shows up here), the
sites D84 leaves without a country shown with one (0), statuses without a reason, and journal rows
of the run that write another status. (The window metric counts every date
retirement the window keeps, D20's and the non-site types included: after the first wave it stays
at 1, Mount Livadiyskaya.)
**After a landed wave:** the sites are shown again at once (the site page, the sitemap and IndexNow's
`last_change` read `scope_status` and the journal at request time; a 410 becomes a page); the static
export (`rebuild_static`, `static_export_check.py`), IndexNow for the un-retired URLs and the Qdrant
vector sync (`api/routes/vector_sync.py`, `not_retired`) bring the globe and the search along. No
card_stats recompute (the lane writes no card input). An un-retired site has no D20 verdict: it is
in the window, so D20 does not ask it. A D57 site is public for the first time: IndexNow's hourly
cycle announces a shown site only when a page column was journalled in the last two hours
(`last_change`), and the un-retire writes none, so announce the new URLs by hand when the image wave
is older (`INSERT_SITES.md` section 6, step 6); the card_stats wave and lane WB follow on the shown
site (steps 7 there).

**IndexNow and a hidden site** (`pipeline/indexnow.py`, `_RETIRED_SITES_SQL`): the removed pages are
the curated sites whose journal wrote `scope_status = 'retired'` in the last two hours and that are
still retired - but not by the row the D57 insert created the site with (`old_value` NULL) while
the site is staged or its insert was undone (`public_sites.d57_staged`, `d57_undone`): that site
never had a page. A D57 site that was shown and is retired again (this lane's rollback: `in_scope`
-> `retired`) is announced like every other removed page.

**The D50 wave since 2026-11-11 (orchestrator decision O17, owner decisions D84 and D149).** Two
things the six need beside their dispute text, each with a command of its own, in this order:

1. **The cards are cleared, not rewritten** (O17: "the six cards are cleared the D47 way, so the
   un-retire needs no new card"). `mechanical/teaser.py d50-clear --run d50-card-clear-<wave>`
   builds the owner run, and the card planner plans its clears although the sites are retired
   (`CARD_DESCRIPTIONS.md` 5.11). A site without a card text passes the card test
   (`card_cleared_sql`, `card_problem`) whatever the order of the journal rows, so the clear may
   land before lane E reads the six or after its write step is accepted - never in between. A
   clear that was undone does not pass it: the old card is back, and no teaser provenance ties it
   to the dispute text (`d50-card-not-cleared` again, and the wave's invariant refuses it).
2. **The Baltic Sea Anomaly holds no country** (D84: "Empty / international waters, no country
   page"; D149: "Globe only: no route without a country"). It holds `'Baltic Sea'` (read
   2026-11-11, written by no journalled lane); shown with it, it would get `/sites/baltic-sea/...`
   and a country hub. A lane `country-d84-<wave>` (`identity_lanes.country_d84_lane`, planner
   `mechanical/country_d84.py --write --wave <wave>`, stamp `<wave>_mechanical-country-d84`,
   directory `mechanical_country_d84/<wave>/`, test id `D84/country`)
   empties the cell: a cell lane whose one column may be emptied (`Column.clears`), premise the
   row's name, point **and scope status**, and an invariant inside the transaction that every
   planned site holds no country afterwards and is one `lane.D84_NO_COUNTRY_SITES` names. It
   writes the site **while it is retired**, and the premise makes that a guard: guard 5 runs on
   the apply and on `ROLLBACK.sql` alike, so the reversal refuses a site that is shown. The
   planner lists a row that is no curated row, is named otherwise
   (`name-moved`), holds no country (`already-empty`) or another one (`stored-value-moved`), is
   not retired (`row-not-retired`), or
   whose `country` journal does not end at the live value; it stops for a row the read lost and
   for a wave that has journalled a row. It is a wave like the un-retire it is paired with: a
   stamp is applied once, so a write that was undone is planned again under the next label
   (`2026-11-12b`) - the row holds `'Baltic Sea'` again and its journal ends there.
   The un-retire shows a D84 site only without a country: the planner skips it
   `d84-country-not-cleared` (after its dispute text and its card), and `unretire_violation_sql`
   refuses it inside the transaction. Its premise holds the country, so `scope_unretire.py
   export` is run after the country lane's apply. The route side needs no code: the site pages,
   the country hubs, the sitemap and IndexNow read `public_sites.curated_page` (curated, with a
   country, not retired), the popup links a curated site without a country by its id
   (`/site.html?id=`), and that URL answers 301 to the globe focus (`api/routes/sites_html.py`).

```bash
PY=./.venv/Scripts/python.exe
MW=scripts/remediation/mechanical/teaser.py
C=scripts/remediation/mechanical/country_d84.py
A=scripts/remediation/mechanical/apply.py
# 1. the cards (CARD_DESCRIPTIONS.md 5.11 and 5.4)
$PY $MW d50-clear --run d50-card-clear-<wave>      # read-only; the owner run's OUTCOMES.jsonl
$PY $MW plan --run d50-card-clear-<wave> --step N  # then both lanes of the step, and accept --step N
# 2. the country of the Baltic Sea Anomaly
W=<wave>                                           # the day, e.g. 2026-11-12; the next letter (2026-11-12b) for a write that was undone
$PY $C --write --wave $W                           # read-only: mechanical_country_d84/$W/ READ.jsonl, PLAN.jsonl, SKIPPED.jsonl, PLAN.md, ROLLBACK.sql
$PY $A --lane country-d84-$W --check-primitive
$PY $A --lane country-d84-$W --verify              # before: "... that still hold one" = 1
$PY $A --lane country-d84-$W --emit
$PY $A --lane country-d84-$W --rehearse
$PY $A --lane country-d84-$W --probe-guards        # incl. invariant-country
$PY $A --lane country-d84-$W --apply
$PY $A --lane country-d84-$W --verify              # after: 0; "curated shown rows without a country that D84 does not name" = 0
$PY $A --lane country-d84-$W --rehearse-rollback   # now, while the site is retired: guard 5 refuses it once the site is shown
# 3. the wave: a fresh export, the next label
$PY $U export && $PY $U write --wave <wave>
```

`--write` is refused while `mechanical_country_d84/<wave>/` holds a plan (a delivered plan is never
replaced), when the wave's stamps hold a journal row (a wave that has written is never re-planned)
and when the read leaves nothing to write. The read-back of a `country-d84-<wave>` lane also counts the
`card_stats` rows whose `civilization` differs from the site's country: it rises by one, because a
card_stats wave never empties a column and lists this site `new-value-null` (the card keeps
`civilization = 'Baltic Sea'`). **Undo, in this order:** the un-retire wave's `ROLLBACK.sql` (the site
is retired again), then `mechanical_country_d84/<wave>/ROLLBACK.sql` (the country is back), then the card
step's undo (`CARD_DESCRIPTIONS.md` 5.6) - never a D84 site shown with a country, never a D50 site
shown with the card the clear removed. The first two are held by guards, not by this order alone:
the country lane's `ROLLBACK.sql` run first is refused by its guard 5 (the premise holds
`scope_status = retired`; nothing is written), and a card that the card step's undo put back is
not one the un-retire shows a site with (`CARD_DESCRIPTIONS.md` 5.11, Undo). **After the undo** the
whole part can be made again: a new `d50-clear` run and step, `country_d84.py --write` under the
next wave label, a fresh export and the next un-retire label - no stamp is used twice.
Tests: `tests/remediation/test_mechanical_country_d84.py`,
`test_scope_unretire.py` (`test_the_baltic_sea_anomaly_waits_until_its_country_is_emptied`,
`test_a_site_d84_leaves_without_a_country_passes_only_without_one`,
`test_a_d50_site_passes_only_without_a_card_or_with_one_judged_against_its_text`);
`mechanical/mutation_sweep.py d84` (26 cases) and `"d50 sql" "d50 plan"` (the card test among them).

---

## 3. The served image (O6)

`scripts/remediation/served_image/` (`state`, `commons`, `precheck`, `vision`, `plan`, `run`),
written by the shared image writer `scripts/remediation/gallery_audit/chunk_writer.py`.

### 3.1 How a site's served image is chosen (read at the source)

* The **site page** (`api/routes/sites_html.py`) and the country hub show the first `wiki_images`
  row of the site that is not excluded, `ORDER BY is_hero DESC, is_lead DESC, sort_order`
  (`gallery_audit.worklist.served_row`); the hub falls back to `unified_sites.thumbnail_url`.
* The **globe popup** (`SitePopup/gallery/useGalleryData.ts`: `heroImageOverride || thumbnailUrl ||
  wikiHero`) and the static export's `im` show `thumbnail_url` first.

A site therefore serves its served row on the page and its `thumbnail_url` on the globe. The lane
checks the page's image (or, without a live row, the thumbnail) and then points the thumbnail at
the checked image, so both show the same confirmed picture (`gallery_audit/decide.py` rule T1).

### 3.2 The pre-check is evidence, not a filter

`precheck.py` marks a served image **CONFIRMED** when its Commons file is the site's Wikidata image
(P18) or lies directly in the site's Commons category (P373) - read from WD1's harvest, the file's
categories asked of Commons once. The design sent only the unconfirmed images to the vision check.
**Measured before relying on it** (section 5): of the 10 served images the fresh acceptance
(`draw-2026-09-25b`, stage 1) judged WRONG, the pre-check CONFIRMS 8 - three by P18 (Thasos: a
satellite view of the island; Grabbist Hillfort: the town seen from the hill; Gilwern Hill: a
tramway) and five by P373 (an information panel at Kłopot, a ritual photo at Iximche, a moss
photograph at Mynydd Carningli, a mountain view, the Tayma stones in the Louvre). A pre-check
CONFIRMED is wrong about as often as the images overall, so **every served image goes to the vision
check** (`export-check --population all`, the default). `--population unconfirmed` is the original
design, kept as an explicit choice only. The pre-check's status travels with each decision as
evidence.

A site that serves **no** image is `no-image` and its item is never read: the pre-check stops there,
so the claim of such a site is not in `PRECHECK.jsonl` at all. `export-replace` reads it itself
(`wanted_files`) and asks about those files, which is the only place a claim of a site without an
image can be examined; the no-image report of section 3.5 reads the same claim for the same reason.

**This departs from the specification, which sends only the images the pre-check does not
confirm, and needs the orchestrator's (or the owner's) sign-off before the run**, recorded in
AUDIT_LOG: `all` checks about 4,084 served images (about 341 check batches of 12), `unconfirmed`
about 1,184 (about 99 batches) - measured populations of section 5. Without the sign-off, run
`export-check --population unconfirmed`: the plan then keeps a pre-check CONFIRMED image unchecked
(`plan.py`, `decide_site`).

### 3.3 The two vision stages

* **served-check** (12 images per batch agent): `depicts` (the site itself, its remains, a drawing
  or reconstruction of it, or an object found there), `region_or_type` (region, landscape, town, a
  view from the site, a map, a generic example, a portrait, a museum object not from the site, a
  panel, plants or animals), `other_site` (a namesake, a neighbour, a comparison). The picture is
  the file production serves: a gallery row from the offsite copy of the image tree
  (`C:/PythonProjects/AncientMap-Offsite`, accepted only at the row's `file_size_bytes`; read on
  2026-09-26: no VPS image is newer than the copy), a thumbnail by its URL. A thumbnail whose
  address serves no picture but names a Commons file Commons still holds as a still picture is
  shown through that file's 1280 px rendering and carries a repair - that rendering's URL (all 262
  Commons `/thumb/` thumbnails ask a width Commons no longer renders - HTTP 400; 10 are the only
  image of their site). One whose file is gone, or is no still picture, is recorded `unfetchable`
  and goes to replacement.
* **served-replace** (candidates packed to at most 36 pictures per agent, a site never split): for
  every image the check did not call `depicts`, every other live gallery row (`G1`, ...) and the
  item's P18 and first 12 P373 files the gallery does not hold (`W1`, ...), each shown as a file.
  The agent gives each a verdict and picks the best one it called `depicts` - a `G` whenever one
  depicts the site - or none. A `W` file is shown - and stored when picked - as its 1280 px Commons
  rendering, and only when it is a still picture (`commons.picture_url`: JPEG, PNG, GIF, WebP,
  TIFF, SVG). `cmtype=file` lists every file of a category; measured on 2026-09-26, a PDF, a WebM
  and a DjVu answer a JPEG page or frame as their rendering and an MP3 or FLAC Commons' file-type
  icon, so the MIME type decides. A file that is no still picture, or whose rendering is not
  served, is listed under `unavailable` in `EXPORT_REPLACE.json` and never stops the export. The
  original is never stored: the first 12 originals of Category:Casa Grande Ruins National Monument
  are 9.0-20.1 MB each (measured 2026-09-26), a TIFF original no `<img>` can show.

### 3.4 The plan (`plan.py`) - one rule per outcome

| outcome | when | rows (rule) |
|---|---|---|
| confirmed | the check says `depicts` | `thumbnail_url` := the served row's local file if it names anything else (`wd2-align`); a repaired thumbnail := the rendering of its file the check was shown (`wd2-thumb`) |
| replaced | a `G` pick | hero flag off the old hero, onto the pick (`wd2-hero`); thumbnail := the pick's local file (`wd2-align`); every live row judged `other_site` - the served one by the check, a `G` by the replacement stage - excluded (`wd2-exclude`); a `region_or_type` row stays in the gallery |
| cleared | no `G` depicts | every live row (each judged: the served one by the check, the rest as candidates) excluded and unheroed (`wd2-exclude`); thumbnail := the confirmed `W` file's rendering the agent was shown, else NULL (`wd2-thumb`) |
| no image | the site serves nothing | nothing; the measured reason is the answer's `basis` in `REPLACE.jsonl` |
| claimed | the site serves nothing, its item claims a file (P18/P373) and a claimed file was called `depicts` | thumbnail := the rendering the agent was shown (`wd2-thumb`) - the whole write, the site has no image row to move |
| unjudged | a claim-only plan, the site serves an image this run did not judge | nothing; the site keeps what the delivered run left it |

A live row nobody judged is never excluded (the plan refuses). Chunks of at most 100 sites; a
cleared site is named in its chunk as one that may lose its last live image.

### 3.5 Runbook

Order: after the scope review's waves (a retired site is not read), after L5 and WD1's harvest.
Before `export-check`: the orchestrator's sign-off on `--population all` (section 3.2), recorded in
AUDIT_LOG.

```bash
PY=./.venv/Scripts/python.exe
S=scripts/remediation/served_image/run.py
R=output/remediation/served_image/served-image-2026-09-27     # the date names the journal stamp
H=output/remediation/handoff/served-image-2026-09-27

$PY $S read --run-dir $R                        # production, read-only -> READ.json (written once)
$PY $S precheck --run-dir $R                    # WD1's harvest; refuses a shown site it lacks;
                                                # PRECHECK.jsonl/.json written once (a new harvest
                                                # is a new run directory, from `read` on)
$PY $S export-check --run-dir $R --handoff $H-check  # pins READ.json's and PRECHECK.jsonl's sha256
#   per batch B (check-001, ...; up to 16 agents at once):
$PY $S brief --run-dir $R --handoff $H-check --batch-id B    # the agent's full instruction
#   (the agent opens each picture with its Read tool, answers, runs check-answer, records with
#    opus_handoff.py answer)
$PY scripts/remediation/opus_handoff.py validate --dir $H-check
$PY $S import-check --run-dir $R                # -> CHECK.jsonl (unfetchable thumbnails included)
$PY $S export-replace --run-dir $R --handoff $H-replace   # prints "questions": N
#   --claimed-only instead exports only the sites that serve no image while their Wikidata item
#   claims a file: for a run that does not re-judge the served images (they were judged and
#   delivered on 2026-09-30). It is refused while a judged image failed, its record carries no
#   check_sha256, and the plan then leaves every site that serves an image as "unjudged".
#   only when N > 0 (with N = 0 no handoff exists; import-replace says so and `plan` goes on):
#   per batch: brief / check-answer / answer as above, then validate --dir $H-replace, and
$PY $S import-replace --run-dir $R              # -> REPLACE.jsonl
$PY $S no-image-report --run-dir $R             # -> NO_IMAGE_REPORT.jsonl, NO_IMAGE_SUMMARY.json
$PY $S plan --run-dir $R                        # -> chunks/chunk-NNN, EXPECTED.jsonl, PLAN_SUMMARY.json
```

`EXPORT_REPLACE.json` names, per site, every Wikidata file that was not shown (`unavailable`:
`missing`, `not a picture` with its MIME type, or `unfetchable` with the refusal) and every failed
image without a candidate (`without_candidates`) - those sites are cleared.

### 3.6 The no-image report (`no_image_report.py`) - one measured reason per site

The goal asks for the no-image remainder to be reported **per site with its measured reason**, not
left open. This is the one clause no vision model can block, and it writes nothing outside the run
directory. A row per curated site that serves no image, plus one per retired curated site, with the
claim it was decided on, the state the export recorded for that claim, and a `detail` sentence in
words. `NO_IMAGE_SUMMARY.json` carries the counts that close over the read
(`curated = shown + retired`, `shown = confirmed + unconfirmed + no_image`) and
`addressable_remainder`, the number the goal counts down.

The five reasons, in the order they are decided: `no-wikidata-item` (the pre-check found no item),
`no-image-claim` (the item holds no P18 and no P373), `claimed-no-file-named` (the item names a P373
category and the category lists no file - `wanted_files` is the one reader, so such a site is
invisible to `export-replace`, which asks only about named files), `claimed-awaiting-vision-check`
(the claim named a file and the run exported candidates) and `claimed-no-file-is-a-picture` (every
named file is no still picture). Retired curated sites carry `retired`.

It refuses by name instead of counting: a claiming site the export does not list, a site the
export asks about that does not serve nothing, an export pinned to another pre-check, a shown site
without a pre-check row. The export is read exactly when a claim names a file.

Measured on production 2026-10-05 (run `served-image-2026-10-05`): of 5,004 curated sites 104 are
retired, 3,661 serve an image (2,722 the item vouches for, 939 it does not) and 1,239 serve nothing
- 307 without a Wikidata item, 688 with an item that claims no image, 4 whose category names no
file, 240 open. `claimed-no-file-is-a-picture` is reachable but measured 0.

Per chunk, in order, each accepted with 0 deviations before the next:

```bash
CW=scripts/remediation/gallery_audit/chunk_writer.py
C=$R/chunks/chunk-001
$PY $CW $C --check               # offline: the files are the plan's, no DELETE
$PY $CW $C --rehearse            # APPLY.sql with COMMIT -> ROLLBACK against production
$PY $CW $C --apply               # the write, then the two-way read-back (plan = journal = data)
$PY $CW $C --readback            # read-only, again
$PY $CW $C --rehearse-rollback   # ROLLBACK.sql on the landed rows, rolled back
$PY $S accept --run-dir $R --chunk $C   # read-only: every site serves what the plan says
```

What the gates check: inside the transaction every planned site is curated, every image row lives
on its site and still holds its old value, exactly the planned rows move, at most one hero per site,
no hero on an excluded row, a site keeps a live image unless its chunk names it; the read-back
compares plan, journal and data both ways. `accept` re-reads production and names every site whose
served row or thumbnail differs from `EXPECTED.jsonl`, or that has two heroes or an excluded hero;
it exits 0 only with 0 deviations.

**Undo** of a landed chunk (after its `--rehearse-rollback` passed):

```bash
$PY - <<'EOF'
import sys; sys.path[:0] = ["scripts/remediation", "scripts/remediation/gallery_audit"]
from pathlib import Path
import chunk_writer as CW
d = Path("output/remediation/served_image/served-image-2026-09-27/chunks/chunk-001")
chunk = CW.check_delivered(d)
proc = CW.pv.run_psql((d / "ROLLBACK.sql").read_text(encoding="utf-8"), check=False)
print(proc.returncode, proc.stdout, proc.stderr)
print(CW.readback(chunk, rollback=True))     # [] = every row is back at its old value
EOF
```

**After the last accepted chunk - the card_stats recompute.** The chunks change a card input:
`has_thumbnail = bool(thumbnail_url)` (`api/cardgame/generator.py`, `site_card_stats`) turns false
for a site cleared to NULL and true for a site that had none and gets a `W` pick; `thumbnail_url`
is one of the card inputs (`mechanical/card_stats.py`, `INPUT_COLUMNS`). The image rows count as
before - an exclusion deletes no row, and the card counts every row. So a card_stats wave of its
own follows, through the mechanical lane like every card_stats wave (`card-stats-<label>`, a new
label):

```bash
CS=scripts/remediation/mechanical/card_stats.py
W=2026-09-27                               # a card_stats wave label no earlier wave used
$PY $CS --wave $W --export                  # production, read-only -> mechanical_card_stats/$W/export/
$PY $CS --wave $W --write                   # PLAN.jsonl, PLAN.md, SKIPPED.jsonl, BASIS.json, ROLLBACK.sql
L=card-stats-$W
```

then the gates of section 2.1 with this `L`, in the same order (`--check-primitive` ... `--rehearse-rollback`),
accepted with 0 deviations. `BASIS.json` and `ROLLBACK.sql` are the applied plan's only when they
come from the `--write` run that is applied (`card_stats.py`'s docstring).

After the chunks: the globe reads the static export, so the new thumbnails show with the next WF
export; the page and the hub read the database at once.

### 3.7 The import-hero lane (WD2/IH) - the 2025 import's own link becomes the hero

Owner decision 2026-10-05, 17:43: the hand-linked image of the 2025 import comes back as the site's
hero. Not a fresh match against Wikidata - *that* picture, the one the owner linked himself.

`scripts/remediation/import_hero/` (`read`, `plan`, `verify`). One source, and it is the only
surviving copy of that hand-linked image:

```
data/raw/ancient_nerds/ancient_nerds_original.geojson   # 2025-12-18, 5,995 features, field Images
```

The loader wrote that field into `unified_sites.thumbnail_url` (`pipeline/unified_loader.py:1200`);
the remediation since replaced, demoted or hid most of those rows. The join (`plan.join_import`)
matches on the source URL first and on the folded title second - the same rule the period lane's
join proved - and carries the ambiguity as a flag instead of picking one.

**The five rules** (`plan.plan`, one `Change` each):

| rule | what it moves |
|---|---|
| `ih1` | the hero flag onto the row of the file the import links |
| `ih2` | the flag off the row that held it |
| `ih3` | an excluded row of that file becomes visible (the site's *first* picture) |
| `ih4` | `thumbnail_url` onto the row that now shows the hero |
| `ih5` | the row's `title`, `author`, `license`, `license_url`, `original_url`, `commons_page_url` and the file's size - all of them name the same file, so a row can never credit one picture while showing another |

`ih5` is why the shared writer's `WRITABLE` carries `title`, `license` and `license_url`: a fetch
that wrote the pixels but no attribution would leave a row crediting its previous file.
`PAGE_COLUMNS` (`pipeline/utils/public_sites.py`) is untouched - a test binds that set to the exact
SELECT the page renders.

**Two refusals, both named per site** in `IMPORT_HERO_REFUSALS.jsonl`:

* `local_file_too_small` - the row exists but its local derivative is under 1600x900. The plan takes
  a `fetched` manifest of 1600 px downloads (`import_hero/fetch.py` builds one entry per site: the
  eleven `FETCH_COLUMNS`, refused by name when the download does not carry all of them); without one,
  the site is refused rather than promoted onto a picture too small to show. Measured 2026-10-05:
  380 of the 807 already serve their import file and only lack the flag, 427 must replace the file
  first. The local name follows the owner's decision of that day: **the Commons name verbatim, only
  the extension becomes `.webp`** - production holds two conventions (26,027 rows named after a
  readable title, 18,746 after the Commons name), and the name is public, so the wave picks one
  instead of adding a third. The file lands in the offsite copy of the image tree, which this lane
  reads as the picture (section 3.2), and the VPS copy has to follow it - the two must not drift.
* `no_target_row` - no row of that site holds the file. 133 of them have no row at all and 59 link
  no Commons file, so no row can be named; those two groups are the owner's `thumbnail_url` decision,
  not gallery rows. The remaining 410 need an INSERT, which this writer does not do
  (`chunk_writer.lint_statement` refuses INSERT; `apply_remediation_change()` is UPDATE-only).

**The INSERT wave, applied 2026-10-06** (runs `-006`, `-007`, `-008`). Measured on the read
`9a5c3b28…` (4,900 shown sites, 47,691 image rows):

* **The fetch: 417 targets, 147 files, 270 refusals by name.** The 476 `no_target_row` sites split
  into 150 that carry no image row at all (the owner's decision of 2026-10-05, 18:32 — 57 of them
  were downloaded before the insert plan refused them, because the fetch's target rule is coarser
  than the insert plan's), 236 whose file never arrived, and 90 that got a row. All 147 files were
  verified against their manifest on the offsite tree, packed, transferred and verified again inside
  the api container: **147/147, 0 missing, 0 size mismatches**, the served tree at **50,239 `.webp`**.
* **The wave: 87 rows over 2 chunks, 1,376 journal rows**, both chunks through the five steps of
  section 3.6 (`insert_writer.py`, the shared writer's five commands over a statement that creates
  a row), acceptance `ok: true`, **87/87 on all three questions** (read `13bb095a…`).
* **Three sites needed no row at all.** `no_target_row` compared the *title in the import's link*
  with the stored row's name, and Commons' upload slugs differ from the file's title for reasons of
  its own: `The_East_Facade_pf_the_Parthenon…` (a typo in the import) for `…_of_the_…`,
  `East_Terrace_(4961323529).jpg` for `Mount_Nemrut_-_East_Terrace_(4961323529).jpg`, and one title
  that gained `zyklopenhaftes`. All three sites *hold* the file - the fetch resolved the link to the
  same `original_url`. So `plan._target_row` now matches on the resolved upload URL when the fetch
  has one, which is the same key the unique constraint `(site_id, original_url)` holds, and the
  insert plan refuses such a site as `already_holds_the_file`. The three got the hero lane's `ih1` +
  `ih4` instead (run `-007`).
* **A rule that had to be corrected because the acceptance refused it:** `ih4` took the *fetched*
  file name whenever a fetch existed, even where `ih5` never rewrote the row. On those three sites
  that pointed the thumbnail at a file nobody had ever fetched. The thumbnail now names the row the
  site serves, and takes the fetched name only where the wave renames that row (run `-008`, 3 rows,
  acceptance `ok: true`). The acceptance learned the same identity: with the fetch manifest it
  accepts a served row by its upload URL instead of the slug in the import's link.

**Three columns the fetch does not carry, measured on production 2026-10-06:** `wiki_images`
declares `is_lead`, `sort_order` and `source_type` NOT NULL without a default, so the insert
statement has to write them. `sort_order` is derived (the next free number of that site), `is_lead`
stays false (the import's link is the owner's picture, not a measured lead image) and `source_type`
is `wikimedia`, which 49,683 of the 49,691 curated rows carry. The journal therefore carries
**fourteen** rows per inserted site, not eleven.

**A site whose every row is hidden today** is named `may_empty` in its chunk header
(`Planned.may_empty`), not excluded from the wave: unhiding the row gives it its *first* picture,
which is not a hero move, and a reversal that restores "no image" is a faithful undo the writer's
guard would otherwise refuse (measured 2026-10-05: 35 of 1,555 sites, and the pilot's 3 of 100 that
made `--rehearse-rollback` stop). The guard stays strict; the exception is on the record.

**What the wave is proven at, in four layers** (measured 2026-10-06): the acceptance's 87 of 87 on
a fresh read; 147 of 147 files verified against their manifest inside the api container; **87 of 87
files over HTTP - `200`, the manifest's exact `Content-Length`, `image/webp`, including the 78 whose
file name carries a space**; and 8 of 8 sampled site pages naming the inserted file. The last layer
is the one that catches what the container check cannot: a name nginx refuses or a URL a browser
mangles. The canonical page form is the one `sitemap-sites.xml` lists,
`/sites/<country slug>/<name slug>-<site_id[:8]>`; `sitemap-sites.xml` holds exactly 4,900 URLs, the
shown curated sites.

**The acceptance** (`import_hero/verify.py`) asks production, never the plan: for every site of the
wave's chunks, does the page serve the file the import links, does the thumbnail name that row, and
is there exactly one live hero row. It writes `ACCEPTANCE.json` and names every site that fails a
question. `served_image/run.py accept` is the other acceptance and asks a different question
("does production equal this lane's `EXPECTED.jsonl`"); the import-hero lane writes the shared
writer's `PLAN.jsonl` and no `EXPECTED.jsonl`, and its question is the owner's - is *this* picture
the one on the page.

```bash
PY=./.venv/Scripts/python.exe
R=output/remediation/import_hero/import-hero-2026-10-05-002
IH=scripts/remediation/import_hero
# 1. read production (read-only) -> READ.json, and the join -> IMPORT_CLAIMS.json
# 2. plan (read-only, writes only into the run directory) -> chunk-001..016/,
#    IMPORT_HERO_REFUSALS.jsonl, IMPORT_HERO_SUMMARY.json
# 3. per chunk, the writer's five steps in section 3.6's order, each accepted with 0 deviations
# 4. acceptance over all chunks -> ACCEPTANCE.json
```

Applied 2026-10-05 (`c4976a9`, `b5aa98c`): 1,555 sites, 4,642 rows, 16 chunks, 35 `may_empty`,
1,555 of 1,555 on all three acceptance questions (read `0e62aea4…`, 2026-10-05T17:58:27Z). Replanning
the same lane over a fresh read yields **0 rows** (`REMAINDER.json`, run `-003`) - the lane is at its
end, and what it still refuses is 807 `local_file_too_small` + 469 `no_target_row`, both by name.

Applied 2026-10-06: the 807 `local_file_too_small` first (runs `-004`, `-005`: 310 sites fetched and
accepted 310 of 310), then the INSERT wave (runs `-006`, `-007`, `-008`, above). After all of it the
read of run `-008` counts **4,900 shown curated sites, 1,344 of them without a live hero, 0 sites
with two**, 47,778 image rows and **583 live heroes still under 1600x900** (552 after this wave: 31
of them lost the flag to a fetched 1600 px row). Both of those counts move again in §3.7.2, where the
owner lowered the floor for 243 sites.

**The thumbnail question, asked properly** (2026-10-06): of the shown curated sites with a live
hero, **all 3,556 name the served row** - the T1 rule holds everywhere it is visible. A first
measurement without the `scope_status IS DISTINCT FROM 'retired'` filter reported "54 sites whose
live hero's thumbnail points somewhere else" (32 remote `upload.wikimedia.org` URLs, 22 a local
path naming another file); **all 54 are `retired`**, which the site does not render. A number that
reads like a defect and is not one usually means a filter is missing, not that the database is
wrong.

### 3.7.1 What is left, and why each class cannot be closed from here (measured 2026-10-06)

"Without a live hero" is the stricter question than "shows nothing". `served_row()`
(`ORDER BY is_hero DESC, is_lead DESC, sort_order` over the rows that are not excluded) is what the
page actually serves, so a site with rows but no hero flag still shows its lead row. The four
numbers that describe the finished state, over the 4,900 shown curated sites:

| the page… | sites |
|---|---:|
| serves a gallery row | **3,578** |
| serves only its `thumbnail_url` | 153 |
| **serves nothing at all** | **1,169** |
| shows two heroes at once | 0 |

(Before the floor wave of §3.7.2; after it, measured with the same script over the same question:
3,616 / 140 / 1,144 / 0.)

The 1,169 split by cause, and why no write closes them from here:

* **852 carry no image row at all.** 150 of them are the owner's decision of 2026-10-05 (18:32) -
  a site with only a `thumbnail_url` gets no gallery row made up out of nothing; the other 702
  never had one either. Nothing to serve means a **new picture** is needed: that is the candidate
  search (`import_claims`, P373 categories) and its vision stage, not this writer.
* **317 have rows, and every one of them is excluded** (171 sites one row, 54 sites twenty). Those
  exclusions are the vision lane's recorded decision (`remediation_change_log.test_id =
  'WD2/served-image'`, run stamps `served-image-2026-09-30-*`, 2,072 rows over 354 sites). These are
  exactly the sites rule `ih3` unhides when the import's picture *is* one of their rows - and after
  the waves above it unhides not one of them, so for these 317 the import's picture is no row of
  the site. Un-doing a model's judgement without a new judgement is not a thing this lane may do.
* **The 270 refusals of the INSERT fetch, by class** (`FETCH_FAILURES.jsonl`, counted by pattern):
  213 the Commons original is itself narrower than 1600 px (a fetch cannot deliver pixels the file
  does not have), 15 without `author_url`, 12 without `license_url`, 11 panoramas 1600 px wide and
  under 900 px high, 9 Commons hosts no file of that name at all (one API call over all nine
  confirms every page answers `missing`, e.g. `File:Thul Hairo Khan.jpg`), 5 without `author_url`
  and `license_url`, 3 whose name carries a character the served tree may not hold, 1 without author
  and `author_url`, 1 an SVG. **Only the last three are our own rules**, and they would buy 4 sites
  at the price of a naming convention no other site uses; the other 267 are facts about the files.

The 583 live heroes under 1600x900 are the same story from the other side: their row holds the
owner-linked picture, but the Commons original of that picture is narrower than the lane's floor.
Both numbers are floors this lane set itself, and raising either is a decision, not a fix.

**The list behind those numbers**: `output/remediation/import_hero/RESTBESTAND_2026-10-06.jsonl`,
1,169 lines, one per site, with its class, the rows it has, what the 2025 import links, what the
import-hero lane refused it for and **what would close it**; the counts are in
`RESTBESTAND_2026-10-06_SUMMARY.json`. The four closers, measured per site and not assumed:

| what would close it | sites |
|---|---:|
| `no_picture_at_all` - the import links nothing, and none of these carries a wikidata id | **1,081** |
| `import_picture_is_no_row` - the import links a picture that is no row of the site | 36 |
| `import_picture_never_fetched` - such a picture, refused by the fetch (`FETCH_FAILURES.jsonl`) | 26 |
| `import_picture_too_small` - the picture is a row, but its local file is under 1600x900 | 26 |

A count is a fact about today; that file is what the next campaign works from.

### 3.7.3 The candidate search (2026-10-06): a name is what a picture-less site still has

`no_picture_at_all` is the largest class of §3.7.1 and the only one nothing this lane wrote can
close: 1,081 sites have no gallery row, no `thumbnail_url` and **no Wikidata item** (852 of them),
so `vision.wanted_files` answers an empty candidate list for them - there is no P18 and no P373 to
read. Owner decision 2026-10-06: build the search, let the model judge every candidate, and let the
INSERT lane write only what it confirmed.

`scripts/remediation/candidate_search/` (`search.py`, `run.py`) asks Commons two questions per site
and keeps what reaches the floor:

* `search(f"{name} filetype:bitmap")` - the file namespace. **`filetype:bitmap` is not a nicety**:
  without it the same query answers scanned books (measured: all five hits for *Monte Lazzu* are
  PDFs from a library digitisation project).
* `search(f'intitle:"{name}" filetype:bitmap")` - the title form. A name with a comma or a qualifier
  (*Wamanmarka, Lima*) matches nothing here; that site is then refused by name rather than searched
  for something that merely resembles it.
* `members(name)` - the category that carries the site's own name, kept because a category is named
  after its site where a search only matches words. Measured nearly empty: **0 still pictures for 9
  of 10** sites on the first sample (Cerna has a category, its two files are not pictures).

**Measured, twice, before and after the code existed.** A 25-site sample of the class: 164 candidate
pictures, **141 of them 800x300 or larger**, **13 of the 25 sites** carrying at least one. The pilot
over the first 100 sites of the class (`CANDIDATE_SUMMARY.json`): **51 sites with candidates, 485
candidates**, and 49 refused by name - 45 `no_candidate` (Commons names no file for them at all) and
4 `all_too_small` (pictures exist, none reaches the floor).

Two facts about that run that are worth more than the headline:

* **`Commons.imageinfo` never returns a size.** It asks for `url|mime|size|sha1`, so 164 candidates
  measured `0x0` until `Commons.sizes` asked again with `dimensions` in `iiprop`. A floor checked
  against a size nobody asked for is no floor.
* **A candidate is not a picture of the site.** The same sample answers a cat in Sidi Bou Said for
  the site *Sidi Said* and a church in the Philippines for *Las Capellanías*. So the search decides
  nothing about whether a candidate depicts its site - it only decides what is worth showing. That
  is the judge's question, and only a `depicts` verdict reaches the fetch and the INSERT lane.

**The judge's answer to that question, measured on the pilot's first three sites** (23 candidates,
one verdict each, `VERDICTS_PILOT.jsonl`): **3 `depicts`, 7 `region_or_type`, 13 `other_site`** - a
precision of **13 %**, and **1 site in 3** with at least one picture of itself. The misses are not
near misses: for *Gonnus* the search returned **three pictures of Mars** (`Gonnus Mons`, the USGS
Arcadia MOLA maps), four bronze coins, a 1830 steel engraving and the modern village; for *Cerna,
Croatia* graves of a different Cerna in Bucharest, a barracks in Brno and a ski slope in Slovakia;
for *Smythapark* a farm, a field path and a treehouse.

**The same question, measured over the run's real candidates, is better than the pilot.** The full
search (`CANDIDATE_SUMMARY.json`): of the 1,081 sites, **595 carry candidates (55 %) and 5,809
candidate images reach the floor**; 486 sites are refused by name - 461 `no_candidate` (Commons names
no file for them at all) and 25 `all_too_small`. The first 8 sites of the judgement export (65
candidate images, one verdict each): **12 `depicts`, 18 `region_or_type`, 35 `other_site`** - a
precision of **18 %**, and **2 sites in 8** with a picture of themselves (*Apazzu*, and eleven
photographs of the *Tombeau de Tin Hanan*). Read across the class, the round is worth about **1,050
confirmed images over roughly 150 of the 1,081 sites** - one site in seven.

One judgement call to keep in view: the three `depicts` of the first pilot were **objects found at the
site** (a votive inscription, an Athenian relief "from Gonnoi"), which the vision rule counts as
depicting. Whether a museum object is the right picture for a site page is a question that rule does
not answer; a drawing, a plan or a reconstruction of the site would be, an inscription kept in a
museum is a different thing.

```bash
PY=./.venv/Scripts/python.exe
$PY scripts/remediation/candidate_search/run.py \
    --out output/remediation/candidate_search/candidates-2026-10-06 --limit 100   # a pilot
```

**The judgement (`candidate_search/judge.py`) is the stage that decides.** One verdict per candidate -
`depicts`, `region_or_type`, `other_site` - and **only `depicts` becomes a fetch target**
(`write_targets`: one `(site_id, commons_file)` per site, the largest of them, which is exactly what
the INSERT lane's `run_fetch` takes). The transport is the handoff the project already uses: the code
writes the question, an agent **looks at the bytes** and answers one JSON object per site, the code
checks the answer's shape and records it under the name of the model that wrote it. A verdict is
never taken from the file name or from prior knowledge - the pilot's own miss list is why.

Batches of 36 candidates packed **by site**, so a site is never split across two agents; a site with
more candidates than a batch gets a batch of its own and the surplus is refused **by name**, because a
candidate nobody looks at is one the site could have had. An answer that names a file nobody offered,
judges one twice, leaves one unjudged or uses an unknown verdict lands in
`CANDIDATE_VERDICT_REFUSALS.jsonl` with its reason.

```bash
$PY scripts/remediation/candidate_search/judge_run.py judge-export  --run-dir <run>          # images + questions
$PY scripts/remediation/candidate_search/judge_run.py judge-import  --run-dir <run>          # the batch folders' answers -> VERDICTS
```

`judge-import` reads every `<run>/<batch_id>/<site_id>.answer.json` beside the question it answers,
so an agent that never wrote a file is not half-answered - it is `not_answered` by name. The full
wave is below, after the row rule.

**What the judgement measured, over the run's own first 24 sites** (190 candidates, one verdict
each, run `candidates-2026-10-06`, read `b053ac17`): **55 `depicts`, 84 `other_site`, 51
`region_or_type`** - a precision of **29 %**, and **9 of 24 sites** with at least one picture of
itself. The eight-site pilot read 18 % and one site in four; the misses are not near misses either
(*Gonnus* returned three pictures of Mars, *Cochapata* two Mars-maps and a view of a lagoon).

**The export paces itself, and the `PACE` it defined was dead.** `judge_run.py` declared
`PACE = 1.0` and never read it: the export's client was a bare `httpx.Client`, so the renderings
went out back to back. The pilot's 190 images hid that; the full run asks for **5,809**, and
Wikimedia's robot policy asks for serial requests. The failure would have been quiet - a `HTTP 429`
is a non-200, `judge.download` records it as a **refused candidate**, and the site loses a picture
it could have had, by name, for a reason that was never about the picture. `PacedDownloads` is
`Commons` itself with the search stage's pacing; only the refusal handling differs, because here a
non-200 is an answer rather than an exception. **And `judge-export` writes its prompts only after
it has downloaded every candidate** - the batch folders grow in one step at the end, so a run's
first questions cannot be answered before its last picture is on disk.

**The full judgement, measured (2026-10-07, owner decision "Volllauf über alle 595 Sites").** The run is
**closed**: all **595** sites answered across the 201 batches, **5,739** candidates judged one verdict
each - **1,497 `depicts`, 1,676 `region_or_type`, 2,566 `other_site`**, a precision of **26.1 %** - and
**226 of the 595 sites carry at least one picture of themselves**. Six sites are refused in
`CANDIDATE_VERDICT_REFUSALS.jsonl`, all six of them `shape`: a site with more candidates than a batch
gets a batch of its own and the surplus is refused by name, because a candidate nobody looks at is one
the site could have had.

Read across the class, the round is worth about **226 confirmed images over 226 of the 1,081 sites** -
one site in five of the ones Commons names anything at all. The precision did not improve over the
pilot (13 % over 3 sites, 18 % over 8, 29 % over 24, **26 %** over all 595): the misses are not near
misses and never were - *Gonnus* returned three pictures of Mars, *A Figa* twelve word-match images of
nothing. What improves with the run is the absolute number of sites served, which is what the owner
asked for.

### The INSERT waves

**The INSERT wave of a candidate run needed three things the runbook claimed and the code did not
have.** `TARGETS.jsonl` is a judgement's result; the INSERT lane reads two other files, and until
2026-10-06 only the 2025 import wrote them:

* `judge_run.py insert-claims --run-dir <candidate run> --insert-run <INSERT run>` writes
  `IMPORT_CLAIMS.json` (the URL of the file the judge chose - the fetch reads the Commons file out
  of it) and the `no_target_row` refusal that names the site. Without it the fetch finds no import
  picture in the claims and refuses the wave by name. Claims are **merged, never replaced**: a
  second claim for one site is refused by name instead of overwriting the first.
* `import_hero/run.py read --run-dir <INSERT run>` writes that run's `READ.json`, **once** - the
  import lane gets it from `fetch --start`, which would also have fetched the import's own 417
  targets, so a prepared wave has no other way to get one.
* The row's journalled `reason` and evidence `source` are read **out of the refusal** that named
  the site. Nothing in a candidate wave came from the 2025 import, and a journal row signed with the
  import's name is not an audit.
* **A staged D57 site** (orchestrator decision O12 of 2026-11-10, `INSERT_SITES.md` section 6:
  inserted hidden, `retired` with a `scope_reason` beginning `D57 staged:`) gets its first picture
  before the scope lane shows it. Two reads admit it, by `mechanical.lane.d57_staged_sql`:
  `image_roles/run.py population --run-dir <candidate run> --sites <file>` reads a staged site the
  file names (`population_sql`; a population without `--sites` and D59's credit lane never hold
  one), and `import_hero/run.py read` holds the staged sites and their rows with the shown ones and
  not among `retired` (`read.IN_THE_READ`; `shown_sites` in its summary counts them). `insert-plan`
  therefore plans the row of a staged site that the run's claims name - any other retired site is
  still refused `retired` - and `insert-accept` answers its three questions from a fresh read of
  production alone: no step of the lane asks the site's page, which answers 410 until the un-retire
  (section 2.2).
  **The read says which of its sites is staged** (the `staged` column of every site row, `read.staged`;
  `staged_sites` in the summary), **and the 2025 import's join leaves those out**
  (`plan.join_import(..., staged=...)`: `plan`, `fetch --start`, and `fetch` in a run directory that
  holds a read but no `IMPORT_CLAIMS.json` / `IMPORT_HERO_REFUSALS.jsonl`). The owner's decision of
  2026-10-05 is about the sites the platform shows, and no image role judged the import's picture;
  measured 2026-11-11, 2 of the 37 planned D57 sites (Pella, Nan Madol) join a feature of the import
  by source URL, each with a Commons image, and were refused `no_target_row` - the class
  `fetch --target insert` downloads and `insert-plan` writes. A staged site's claim therefore comes
  from `judge_run.py insert-claims` alone. A `READ.json` whose site rows carry no `staged` column
  (made by code without it) cannot say, and those three commands refuse it by name
  (`REFUSED: N site(s) of the read carry no` ... `column`): read again into a new run directory. `insert-plan`, `accept`, `insert-accept` and `remainder` join nothing and read such a
  run as before.

**The row rule, and what it had to be measured against.** `insert.plan` refused all nine targets as
`no_row_at_all`: *"the owner decided on 2026-10-05 (18:32) that such a site keeps its
`thumbnail_url` and gets no gallery row"*. That reason holds where a `thumbnail_url` exists. The
candidate search's population is the other class: **1,144 of the 4,900 shown sites have neither a
row nor a `thumbnail_url`**, so they show nothing at all (measured on `b053ac17`). **Owner decision
2026-10-06:** those get their first row; the 150 sites that keep a thumbnail_url of their own are
untouched, and their refusal keeps the old wording and its date.

**The five writer steps exclude each other.** `insert_writer.py` takes one of `--check`, `--rehearse`,
`--apply`, `--readback`, `--rehearse-rollback` and names the others as not allowed with it, so the runbook
used to print all five on one line - a command that cannot run (`error: argument --rehearse: not allowed
with argument --check`, exit 2). They are five calls, in that order, each one green before the next.

**The files go to the VPS before the rows: `transfer` (2026-11-11, `import_hero/transfer.py`).** A
row that names a missing file shows a broken picture at once; a file without a row is shown
nowhere. Until this command the step was typed by hand (October's waves left only
`FETCHED_PACKED.json` of a lost scratch script). `run.py transfer --run-dir $I --root $OFFSITE`,
once for all chunks, after `insert-plan` and before the first `--apply`:

* The wave is the file of every planned row (`chunk-0*/INSERT.jsonl`), `<id8>/<filename>`. Each must
  lie under `--root` at its exact-case name and at the byte count its row will hold, and no row of
  the site in the run's `READ.json` may already carry that filename (`insert-plan` refuses a site
  that holds the same `original_url`, but `X.jpg` and `X.png` are both `X.webp`: the row would
  credit one picture and show another). Either one refuses the wave by name before anything is sent.
* sha256 on both ends. The API container is asked, read-only, what production holds of the wave's
  names (the names go over stdin, never onto a command line). A file there with **other bytes**
  refuses the wave and is never overwritten; a file with the **same bytes** arrived on an earlier
  call and is not sent again. The rest is packed (`tar`, uncompressed), copied to
  `/tmp/import-hero-transfer-<sha>.tar` on the VPS, its sha256 compared there, and only then
  unpacked with `umask 000 && tar -C /var/www/ancientnerds/public/data/images/wiki -xkf` (`-k`: an
  existing file is an error; the umask keeps the tree's own modes, files 666 and folders 777,
  measured 2026-11-11). Then every file of the wave is hashed inside `ancient_nerds_api`
  (`/app/public/data/images/wiki`) and compared with the offsite file.
* `TRANSFER.json` is written once, only after that comparison: per file its site, path, bytes,
  sha256 and whether this call sent it. Any failure exits 1 with `REFUSED:` and writes no record;
  the same command is then simply run again (a file that arrived whole is found and skipped). There
  is no rollback of files: a chunk abandoned after the transfer leaves them on the VPS, unshown,
  and the record names them.
* `--rehearse` sends the whole wave the same way into a scratch directory under `/tmp` on the VPS,
  compares the hashes there and removes it (`TRANSFER_REHEARSAL.json`, repeatable). Nothing lands
  in the tree; the question to production is asked too, so it also says what is already there.
* After `insert-accept`: `run.py served --run-dir $I` asks the site for every file of
  `TRANSFER.json` - 200, `image/webp`, and the sha256 the transfer recorded
  (`TRANSFER_HTTP.json`, exit 1 with the files that fail).

`$OFFSITE` is the offsite copy of the image tree, `C:/PythonProjects/AncientMap-Offsite/images/wiki`
- the tree `gallery_audit.vision.Images` reads. The waves of 2026-10 passed the offsite root
instead, so 920 files lie in `AncientMap-Offsite/<id8>/` where no lane finds them; `fetch` now
refuses a `--root` that holds `images/wiki`. **`run.py offsite-merge --run-dir <record dir> --stray
C:/PythonProjects/AncientMap-Offsite --root $OFFSITE`** measures them against production (sha256
inside the API container, read-only) and writes `OFFSITE_MERGE_PLAN.json`; with `--apply` it copies
into the tree what production serves (`copy`; `replace` where the tree holds a stale file of that
name) and writes `OFFSITE_MERGE.json` once. Everything else is named and left: `not_on_the_vps` (a
fetch whose row was never written), `tree_is_production` (the stray file is the stale one),
`not_production`, `case_collision`. The stray files are never moved or deleted. Measured read-only
2026-11-11: 920 stray files (404 MB), 378 `same`, 331 `copy`, 2 `replace`, 16
`tree_is_production`, 193 `not_on_the_vps` (no `wiki_images` row names one of those 193; rows name
274 of the 331, all 16 and both `replace` files).

Measured 2026-11-11 against the VPS, nothing written into the tree: a rehearsal of six copies of
offsite files under site ids production does not hold (names with `ä`, `å`, CJK, `'`, `&`, `;`,
parentheses and commas) - packed, sent, sha256 equal in the scratch directory, `/tmp` empty
afterwards - once with Git's ssh and once with Windows OpenSSH; the same pieces by hand in a
scratch directory (Git's ssh): files 666 and folders 777, a second unpack refused by `tar`
(`Cannot open: File exists`, exit 2), a truncated and a removed file both seen by the comparison;
and on a copy of run `insert-2026-10-07-011`, whose 7 files production holds: `transfer` found all
7 with the offsite sha256 and sent nothing, `served` answered 7 of 7. **Not measured: an unpack
into the served tree itself** - the first real wave is that proof, and its rehearsal comes first.

```bash
$PY scripts/remediation/candidate_search/judge_run.py judge-export   --run-dir <run>          # images + questions
$PY scripts/remediation/candidate_search/judge_run.py judge-import   --run-dir <run>          # answers -> VERDICTS
$PY scripts/remediation/candidate_search/judge_run.py write-targets  --run-dir <run>          # depicts -> TARGETS
$PY scripts/remediation/candidate_search/judge_run.py insert-claims  --run-dir <run> --insert-run $I
$PY $IH/run.py read          --run-dir $I
$PY $IH/run.py fetch         --run-dir $I --root $OFFSITE --target insert
$PY $IH/run.py insert-plan   --run-dir $I
$PY $IH/run.py transfer      --run-dir $I --root $OFFSITE --rehearse   # optional: into /tmp on the VPS, removed
$PY $IH/run.py transfer      --run-dir $I --root $OFFSITE              # the files, before the first --apply
for step in --check --rehearse --apply --readback --rehearse-rollback; do
    $PY $IH/insert_writer.py $I/chunk-001 $step        # one at a time, they exclude each other
done
$PY $IH/run.py insert-accept --run-dir $I
$PY $IH/run.py served        --run-dir $I                              # every file over HTTPS
```

**A wave whose file is the 2025 import's, not the judge's**, adds one step in front:

```bash
$PY $IH/run.py insert-seed --run-dir $I --from-run <the import run> --sites <a file of site ids>
```

**Applied 2026-10-06, run `insert-2026-10-06-001` (the first wave of this lane's candidate
search):** 9 targets, **7 files fetched**, 2 refused by name by the credit rule of 2026-10-05
(17:43) - `Apazzu` carries no `author_url`, `King's apartments Apadana Susa` no `license_url`. One
chunk, **7 rows over 7 sites, 105 journal rows**, all five writer steps green (`plan = journal =
data`, 105 rows, both ways). Acceptance **`ok: true`** on the read `d86789d3` (2026-10-06T20:51:54Z):
7 sites, one hero each, the thumbnail follows the row. The 7 files were verified **byte-exact on
the offsite tree, after the transfer, and inside the api container** (0 missing, 0 size mismatches;
the served tree at 50,246 `.webp`), and all **7/7 live API answers point at the new file and serve
its recorded byte count**. The two refusals are named in `FETCH_FAILURES.jsonl` and in the plan's
`INSERT_REFUSALS.jsonl` - neither site gets a picture from this wave.

**Then the lane ran to the end of its targets, one wave at a time.** Every wave is the same eight steps
and every wave is versioned (`output/remediation/import_hero/insert-*`), so the table is read out of the
runs and not out of a report:

| run | fetched | rows over sites | journal rows | acceptance | production read |
|---|---:|---:|---:|---|---|
| `insert-2026-10-06-001` | 7 | 7 | 105 | `ok: true` | `d86789d3` |
| `insert-2026-10-07-001` | 17 | 10 | 150 | `ok: true` | `55114423` |
| `insert-2026-10-07-002` | 29 | 11 | 165 | `ok: true` | `bd4338e6` |
| `insert-2026-10-07-003` | 34 | 5 | 75 | `ok: true` | `2d21d79c` |
| `insert-2026-10-07-004` | 41 | 6 | 90 | `ok: true` | `e4a5fb6d` |
| `insert-2026-10-07-005` | 84 | 41 | 615 | `ok: true` | `b1bcea27` |
| `insert-2026-10-07-006` | 117 | 33 | 495 | `ok: true` | `439b7ea8` |
| `insert-2026-10-07-007` | 142 | 25 | 375 | `ok: true` | `08a9ceb3` |
| `insert-2026-10-07-008` | 152 | 10 | 150 | `ok: true` | `2b5d53d7` |
| `insert-2026-10-07-009` | 7 | 7 | 105 | `ok: true` | `e0ca173a` |

**The tenth wave is a different one, and it needed a fourth transition.** The first nine took their
file from the judge's `depicts` verdict; this one takes it from the **2025 import's own link**. Seven
sites show nothing although the import links a picture of them and that file was already on the
offsite tree - refused by the 2026-10-06 row decision only because the insert plan had nothing to read:
`fetch --target insert` reads `IMPORT_CLAIMS.json` and `IMPORT_HERO_REFUSALS.jsonl` **out of the run
directory**, and only the 2025 import ever wrote them, into its own runs, over its own target list.
`insert-seed --from-run <import run> --sites <file>` copies the two records out of the run that
recorded them, for the sites named and only those (`import_hero/insert.py:seed_from_import_run`). It
seeds a site **only** if that run refused it as `no_target_row`: every other refusal means the import's
file was refused for another reason - too small, no credit, no rendering - and copying its claim into a
wave would turn that refusal into a written row. Claims are merged, never replaced, and the refusal
carries a `source` and an `evidence_source` naming the run the claim came out of, because the row is
journalled with both and this wave did not ask for that file - the import did.

Seven rows, **105 journal rows**, 0 refusals in the plan, all five writer steps green, acceptance
**`ok: true`** on the read `e0ca173a` (2026-10-07T08:52:33Z), and **7/7 live** with the exact byte
count. The served tree did not grow - it stayed at **50,389 `.webp`**: those seven files were already
served, and what was missing was the row that pointed at them.

**192 sites that showed nothing at all now serve a hero of their own**, each acceptance green on a fresh
read of production and each file verified byte-exact on the offsite tree, after the transfer and inside
the api container. The chain cleans itself: a wave re-offers every target the run knows, and a site that
was already written comes back as `already_holds_the_file` rather than being written twice.

**What the lane's own floor costs this lane, counted.** Over the nine candidate waves the fetch refused
**74 distinct sites** by name:

| reason | sites | what it is |
|---|---:|---|
| the 1600x900 floor | **40** | 25 refused for width (originals 800x600 to 1474x999), 15 for height (stored 1600x474 to 1600x899) |
| the credit rule of 2026-10-05 (17:43) | 26 | no `author_url` (23) or no `license_url` (3) |
| a name the filesystem refuses | 4 | `"` in the Commons title; the lane's rule is the Commons name verbatim |
| a file type with no thumbnail rule | 4 | `.tif`, which the naming rule does not cover |

**Every one of the 40 floor refusals would clear 800x300.** Read out of the candidate run's own
imageinfo and the fetch's own message: the smallest width among them is **800 px**, the smallest height
**474 px**, the largest height 2,560 px, and **none of the 40 is below 800x300** - not one is a strip.

**The import lane's remainder is the same question with a smaller answer, and it is measured**
(`RESTBESTAND_2026-10-07/`). Of the 62 sites that show nothing although the 2025 import links them:
**7** are written by wave `-009` above, **8** clear 800x300 but not 1600x900, **25 are genuinely too
small** (640x480 geograph.org.uk thumbnails, 480x640, one 254x147 - below 800x300 whatever is
decided), **5** are refused by the credit rule and **6** for another reason (four link no
`upload.wikimedia.org` file at all, one carries a `"` in its name, one is 1600x780).

**The owner's floor decision released 40 + 8 = 48 target sites and wrote 37 rows.** The two numbers are
not the same, and the difference is measured rather than estimated: **11 of the 48 carry a second,
independent refusal** that the floor does not touch - **8 at the credit rule of 2026-10-05 (17:43)**
(Tomb of Macridy Bey, Coppa Nevigata, Calf of Eday Cairns, Beckfoot, Museo de la Arquitectura Maya,
Aqueduc Romain, Huayuri, Obelisk of Thutmose I), which this decision does not reopen; **1 at the lane's
own upscale guard** (`Qasr Qaroun Temple`: *"arrived 2560 px wide, wider than the 1152 px original"*, a
picture the fetch will not enlarge into); and **2 as `already_holds_the_file`** (Villar de Domingo
García, Merano), which are not a loss at all - those two already serve that file, which is why the plan
left them alone. So the floor released 37 rows, and the 9 sites it did not reach are 8 credit-rule and
1 upscale refusals. `C:\tmp\floor_gap.py` reads this out of the runs' own `FETCH_FAILURES.jsonl` and
`INSERT_REFUSALS.jsonl`; nothing here is estimated.

#### The `never_fetched` group was never asked for a floor, and its measurement was wrong

`IMPORT_FLOOR_800x300.json` answered the owner's floor question for **the 33 width refusals only**. The
import lane's remainder has three groups, and the other two were not in that file: 14 sites whose file
was already on the offsite tree, and 37 that were never fetched or refused for width. The second group
is what `IMPORT_REMAINDER_SIZES.json` measures, and its measurement was **wrong for two of eleven**.

**The root cause is a lookup, not a file.** `Commons.sizes()` keys its answer by the *canonical* file
name - `canonical_file()` strips the `File:` prefix and normalises underscores and spacing - and the
caller looked the answer up by the **raw** title the 2025 import carries. Two of the eleven links spell
that raw title with the prefix, `File:Llactapata.jpg` and `File:Miniaturk 009.jpg`, so the lookup
returned `None` and `or (0, 0)` turned *"not a key in my answer"* into *"Commons does not hold this
file"*. The other nine, whose raw titles are bare names, were read correctly. Verified against the raw
API, without the wrapper and without the cache: `Llactapata.jpg` is **1842x1024** and `Miniaturk 009.jpg`
is **1024x768**. Both clear 800x300. Corrected measurement: **3** of the 37 clear 800x300, 25 stay
below, and 9 are links Commons does not hold (`Sembel`, `Osiris Shaft`, `Rag-i-Bibi`, `Q'asa Pata`,
`Balcon de Montezuma`, `Chactén`, `Duraz Temple`, `Aké`, `Burnt Mound in Fox Hollies Park` - all named
in `IMPORT_STALE_LINKS.json`).

**Those two are refused for a second reason, and it is the same reason for both.** Their import links
are not `upload.wikimedia.org` URLs at all:

```
https://en.wikipedia.org/wiki/Cusichaca_River#/media/File:Llactapata.jpg
https://en.wikipedia.org/wiki/Temple_of_Artemis#/media/File:Miniaturk_009.jpg
```

The lane accepts an `upload.wikimedia.org` link and refuses every other host as `unreadable_url`, which
is the credit guard the decision of 2026-10-05 leans on. **The lane is left as it is, and the two sites
stay empty**, on a measured basis (`WIKIPEDIA_MEDIA_FORM_PROBE.json`): the form appears **17** times
over the 4,900 curated sites, and **15 of the 17 already serve a picture**, so it costs nothing
elsewhere. Two sites do not justify weakening a host rule the owner set, and there is a reason to
wait: on an en.wikipedia article `/media/File:X` renders the *local* file when one exists and the
Commons file otherwise, so the name alone does not prove which image the curator saw. Both sites'
rows already hold the Commons URL of that same file (`wiki_images.id=79238` for Cusichaca River), so
the picture is one owner decision away.

**What the twelve waves did to the §3.7.1 table**, the same script over the floor wave's read
(`d0c3852a`, 2026-10-06T16:11:30Z) and over the last wave's **acceptance** read (`0b5d7da0`,
2026-10-07T10:14:53Z) - the read after the commit, not the one the plan measured against:

| over the 4,900 shown curated sites | before | after |
|---|---:|---:|
| serves a gallery row | 3,578 | **3,808** |
| serves only its `thumbnail_url` | 152 | 140 |
| **serves nothing at all** | 1,170 | **952** |
| shows two heroes at once | 0 | 0 |
| live hero under 1600x900 | 552 | 809 |
| live hero under **800x300** | 22 | **19** |

230 sites gained a served row in that window: **192 of them are this lane's waves** (every one of the
192 serves in the acceptance read - 0 written sites failed to), and 38 belong to another lane that wrote
in the same window. The floor wave's own baseline above is reproduced exactly from the same script, so
the two columns are comparable.

**The two floor waves (2026-10-07, runs `-010` and `-011`).** The owner released the lowered floor for
the sites that show nothing ("alle offenen punkte nach empfehlung freigegeben", 2026-10-06, AFK), so
both waves carry a `FLOOR.json` of `800x300` and the floor is written into the target lists
(`FLOOR_RELEASE_CANDIDATE.json`, 40 sites, `FLOOR_RELEASE_IMPORT.json`, 8) with the owner's words in
their `owner` field. Wave `-010`: 226 claims, the read `e16c2658`, the fetch at 800x300 returned **184
fetched and 42 refused**, and the plan wrote **30 rows over 450 journal rows** (154 `already_holds_the_
file`, 42 `not_fetched`). Wave `-011`: 8 seeded from the import run, read `ff6ef5ae`, **7 fetched and 1
refused**, **7 rows over 105 journal rows**. All five writer steps green on both, acceptance **`ok: true`**
on `ad068f99` and `0b5d7da0`, **37/37 live** with the exact byte count, and the 191 packed files verified
in the api container (0 missing, 0 size mismatches; the served tree 50,389 -> **50,428 `.webp`**).

**The rehearsal of wave `-010` failed on its own plan, and the reason is in the floor.** `--rehearse`
answered `EXIT 7` with 30 rows inserted and the reversal unable to remove them: `insert.py:637` wrote
guard 3 of `APPLY.sql` from the constants `HERO_MIN_WIDTH`/`HERO_MIN_HEIGHT` (1600x900) while every
other step of the same run - the fetch, the plan, `CHUNK.json` - took the floor as a parameter. The chunk
therefore refused to roll back the very rows it had just written, because their files are 800x300 and the
guard asked for 1600x900. **The floor is now a run parameter down to the last number of the statement**:
`render_apply(..., floor=)`, `InsertChunk.floor`, `chunks_of(..., floor=)`, `write_chunks(..., floor=)`,
`min_width`/`min_height` in `CHUNK.json`, and `cmd_insert_plan` reading `_floor_of(run, None, None)`.

**The writer had the same gap in two places, and `--check` found it before the apply.** `load_chunk`
rebuilt the chunk without the floor and `check_delivered` re-rendered the statement from that rebuild, so
the comparison was 800x300 against 1600x900 and could never be equal: *"APPLY.sql is not the statement
its plan renders - edited or stale; refusing to send"*. Both take the floor from the chunk's own
`CHUNK.json`; a chunk written before that key existed (waves 1-10) served the lane's own floor, so the
absent key means exactly that. Seven tests carry this (three in `TestTheRunServesItsOwnFloor`, four in
`TestTheWriterChecksAtTheRunsOwnFloor`), including the one that says a statement edited *at* a lowered
floor is still refused.

**What is left, measured per site** (`RESTBESTAND_2026-10-07/RESTBESTAND_2026-10-07.jsonl`, **952**
sites, one measured reason each, counted on the acceptance read `0b5d7da0` of wave `-011` and not on a
plan read): **461** the search refused because Commons names no file for them at all, **369** the search
found candidates and the judge saw none of them as a picture of the site, **48** the judge confirmed a
picture and the INSERT lane refused it (the 11 of the floor decision's 48 that a second refusal kept
out, plus the 37 of the earlier waves' credit-rule and filename refusals), 25 `all_too_small` from the
search, and **49** outside the candidate search's population - the sites the 2026-10-06 inventory handed
to the **import lane** rather than to the search, so no INSERT wave was ever run over them. The
classes are 723 `no_row_at_all` and 229 `every_row_excluded`.

**Those 49 are measured now too** (`import-hero-2026-10-07-010`, read `f30dcfa9` of 2026-10-07T11:32:24Z).
The hero lane refuses **all 49 as `no_target_row`** - the import's file is no row of the site, so no
hero promotion and no unhide can reach it; a row would have to be created, which is the INSERT lane.
Seeded 37 of 49 from the import run's own claims (the other **12** the seed refuses as
`unreadable_url`, a link it cannot read as a Commons file), and of those 37 the corrected measurement
splits them: **25** below 800x300, **9** a file Commons does not hold, **2** the Wikipedia link form,
**1** the credit rule. Nothing is writable and nothing was written.

**Two gaps in the record, both found by running that wave and both closed here.** The seed's own
refusals were returned and never written, so a site it dropped left no trace - `SEED_REFUSALS.jsonl`
now holds them, apart from `IMPORT_HERO_REFUSALS.jsonl`, which `insert-plan` reads back as the lane's
own. And `write_chunks` raised "the plan holds no row" **before** writing its refusals, so a wave that
refuses every site lost the only result it had - it now writes `PLAN_REFUSALS.jsonl` first and names
the file in the error. That is where this wave's 385 refusals live (378 `no_target_row`, 7
`local_file_too_small`) out of the 4,900 curated sites the join covers.

**That file was measured twice on this page.** It first named **989** sites, over the acceptance read
`e0ca173a` of wave `-009`. The two floor waves then wrote 37 of them, and the list is regenerated over
the read after their commits: 989 - 37 = **952**, and 989 - 952 reproduces the 37 rows exactly.

**The owner lowered the floor of §3.7.2 twice, and both decisions have been carried out.** The first
was for the sites that *already have* a picture; the second (2026-10-06, "alle offenen punkte nach
empfehlung freigegeben") was for the sites that show **nothing**, this lane's whole population, at
800x300. What the measurements settle is that **800x300 costs nothing in quality here** - of the 48
sites it named, not one is a strip, and 37 of them now serve their page.

**And this lane is closed.** The judgement answered **595 of 595** sites and `TARGETS.jsonl` names 226
of them; every one of the 226 is now written, refused by name, or already written by an earlier wave.
There is no target left in `candidates-2026-10-06` that an INSERT wave has not been run over, and the
owner's floor decision is no longer open.

**The largest class left, 461 sites, was measured twice before anyone spends an hour on it** - both
probes are in `RESTBESTAND_2026-10-07/` and both are negative in a way that closes a door:

* `COUNTRY_QUERY_PROBE.json`: the lane asks `name filetype:bitmap`, `intitle:"name" filetype:bitmap` and
  the category of that name. A fourth form that adds the **country** (`"name" country filetype:bitmap`
  and two variants), on a **40-site sample of the 461**, brings a new, large-enough picture for **0 of
  40**. The refusal is therefore not a query-form problem: Commons answers nothing for these names under
  any of them.
* `BARE_NAME_PROBE.json`: the 461 carry **English descriptive names** - *Al Sanea Tomb*, *Appolonia
  Temple Ruins*, *Arzachena Archaeological Park*, *Apolyanka* - where Commons files the place under its
  own name. **70 of the 461** carry such a descriptor at all; on a **25-site sample of those 70**, asking
  for the bare name brings candidates for **13** (52 %). That is a real gain in candidates and a poor
  gain in pictures: *Cochabamba Archaeological Site* answers **23 pictures of the city**, *Al Hajar
  Burial Mound Field* **14 of the mountain**. The judge would reject them as `region_or_type`, which is
  exactly the failure it exists for - so the route costs several hundred model judgements for a
  double-digit number of sites, and the descriptor list that produces the bare name is crude enough to
  hand it the wrong place (*Cloggs Cave* -> *Cloggs*, *Braughing - Roman Town* -> *Braughing - Roman*).

So this class is not a bug to fix but **a name the curated data does not carry**. Closing it needs the
local name per site - research over 461 sites, and a decision about whether that is worth it. The
honest summary of the whole remainder: **952 sites still show nothing, and none of them has a confirmed
picture that a decision is standing between it and its page** - every one of the 48 the floor decision
named is either written (37) or held by a refusal that floor was never the right lever for (11).

### 3.7.2 The floor the owner lowered (2026-10-06), and exactly what it released

Owner decision, 2026-10-06: *"for these cases the existing picture becomes the hero"* - the size a
local file must reach comes down for the sites that already have a picture. **The floor is a run
parameter, not a second constant**: `run.py plan|fetch --min-width W --min-height H`, written into the
run directory as `FLOOR.json` and read back by every later step of that run, because a plan at one
size and a fetch at another would refuse exactly what the other accepted (`_floor_of`, `run.py`).

The pair is measured, not chosen: of the sites the lane refused as `local_file_too_small`, **every
one holds a row of at least 800 px width and none below**, and the smallest of their heights is
337 px (800x600 and taller for the rest). So 800 px of width clears all of them and no width below
800 would, and the height has to travel with it - hence **800x300**.

Run `-009` (`FLOOR.json`, `IMPORT_HERO_SUMMARY.json`, `ACCEPTANCE.json`, `chunk-001..003`):

* planned **243 sites / 727 rows** in 3 chunks, applied with the five writer steps each
  (299 + 299 + 129 rows), **accepted 243/243/243/243** on the fresh read `d0c3852a…`
  (2026-10-06T16:16:41Z), 0 problems, and **243/243 serve the file over HTTP with the exact
  `file_size_bytes` of their row** (23 of those names carry non-ASCII characters and need URL
  quoting before a request leaves the process - that is a fact about the check, not the site).
* What the floor actually released, counted per promoted row: **131 at 800 px width, 111 at 1600 px,
  1 at 1599 px**. The 112 sixteen-hundred-wide rows were refused only by the *height* half - they are
  1600x600 up to 1600x899, not small pictures. A floor of width alone would have left them stuck
  behind a rule whose own purpose is to keep strip images out.
* **The lane's own floor is empty**: replanning the same read at 1600x900 yields **0 rows / 0 sites**,
  and **every one of the 243 was refused at 1600x900 as `local_file_too_small`** - 0 exceptions. The
  wave is the whole remainder of the hero lane, not a selection from it.
* **Still refused at the owner's floor, by name**: 7 sites, all of them 800 px wide and **177-298 px
  high** (row ids 60884, 73893, 76407, 83714, 93021, 99542, 102572). A 800x177 strip is not a
  picture of a site, and the owner named a width; the height is this lane's own rule and it stops
  there.

Effect on the numbers of §3.7.1, the same script over the wave's two reads (a row counts as served
when it is neither `is_excluded` nor `scope_status = 'retired'`; both columns total 1,284 sites
without a served row, the §3.7.1 table's 153 + 1,169 total 1,322 - one site sits on the other side of
the bucket boundary there, so the two are not to be subtracted):

| over the 4,900 shown curated sites | read `-009` | read after `-009` |
|---|---:|---:|
| serves a gallery row | 3,578 | **3,616** |
| serves only its `thumbnail_url` | 152 | 140 |
| **serves nothing at all** | 1,170 | **1,144** |
| shows two heroes at once | 0 | 0 |
| live hero under 1600x900 | 552 | 772 |
| live hero under **800x300** | 22 | **19** |

The hero count under the lane's own floor *rises*, and that is the point: 243 heroes now point at the
picture the 2025 import hand-linked, 131 of them the 800 px derivative. Under the owner's floor it
falls. Of the rest inventory this wave closed **26 of 26 `import_picture_too_small`** and 12 more
that already had a row (`ih3` unhides the only row of a site that showed nothing). Untouched, because
they need a new picture rather than a lower bar: **1,081 `no_picture_at_all`**, 36
`import_picture_is_no_row` and 26 `import_picture_never_fetched` for the INSERT lane.

#### The same floor, for the sites that show nothing (owner decision 2026-10-06)

The decision above lowers the floor for sites that *already have* a picture. The INSERT lane's
population is the opposite: sites whose page serves **no image at all**, which need a row created before
any size can matter. Owner decision 2026-10-06, in the same conversation: *"alle offenen punkte nach
empfehlung freigegeben"* - every open point is released as recommended. The recommendation was that the
same 800x300 apply here, and it is applied: the two target lists
(`FLOOR_RELEASE_CANDIDATE.json`, 40 sites, `FLOOR_RELEASE_IMPORT.json`, 8) carry the floor and the
owner's words, and both waves write a `FLOOR.json` of 800x300 exactly like wave `-009` above.

48 target sites, **37 rows written**, and the 11-site difference is named in §3.7.3. Nothing else about
the lane changed: the credit rule of 2026-10-05 (17:43), the upscale guard and the filename rule all
still refuse by name, and 800x300 releases no strip on either side - the smallest of the 48 is 800 px
wide and 474 px high.

```bash
PY=./.venv/Scripts/python.exe
IH=scripts/remediation/import_hero
CW=scripts/remediation/gallery_audit/chunk_writer.py
R=output/remediation/import_hero/import-hero-2026-10-06-009
$PY $IH/run.py plan --run-dir $R --min-width 800 --min-height 300
for C in $R/chunk-001 $R/chunk-002 $R/chunk-003; do
    for step in --check --rehearse --apply --readback --rehearse-rollback; do
        $PY $CW $C $step                        # one at a time, they exclude each other
    done
done
$PY $IH/run.py accept --run-dir $R
```

```bash
PY=./.venv/Scripts/python.exe
R=output/remediation/import_hero/import-hero-2026-10-06-006
IH=scripts/remediation/import_hero
# the INSERT wave: the fetch (resumable), the plan, the writer, the acceptance
$PY $IH/run.py fetch         --run-dir $R --root $OFFSITE --target insert --start
$PY $IH/run.py insert-plan   --run-dir $R
for step in --check --rehearse --apply --readback --rehearse-rollback; do
    $PY $IH/insert_writer.py $R/chunk-001 $step   # one at a time, they exclude each other
done
$PY $IH/run.py insert-accept --run-dir $R
```

**The static export is not part of this.** A hero or licence change dates the rendered page
(`pipeline/utils/public_sites.py`), so the globe shows the previous picture until the next export
run; the page and the hub read the database at once and already show the new one.

### 3.8 The close-out of 2026-10-24: D48, D49, D59, the lost pool pictures, the re-check's role

Measured read-only on production on 2026-10-24 (scratch runs under `C:/tmp/closeout/images/`,
nothing written to production).

#### 3.8.1 D48/D49 - the hero moves (`served_image/hero_moves.py`, lane `hero-moves`)

One planner for both decisions, because both are the same write: the hero flag moves from one live
row of a site to another and the globe's `thumbnail_url` follows it (rules `d48-hero`/`d48-align`,
`d49-hero`/`d49-align`). A site is planned for `unflagged` (live rows, no hero flag), `strip` (the
hero is below 800x300), `hotlink` (live rows, but a remote or empty `thumbnail_url`) or `no_author`
(the hero's licence asks for an author, `licenses.credit_columns`, and it has none).

Since 2026-11-11 the planner knows a fifth problem, **`small`** (owner decision D82: the rest lists
"stay live and are searched within D17"; rules `d82-hero`/`d82-align`): the site has none of the
four problems above, its hero is below 1600x900 and it holds another live row of at least 1600x900
(D48's small hero as the census defined it). D48 only listed these sites. Now they run through the
same steps as the other rest lists: `check-pictures` offers the image roles the site's rows of at
least 1600x900 that carry their credit and that no judgement chose, the confirmed pick comes back
through `--check-run`, and the review decides. `small` is named only alone: a site that also
measures one of the four problems is planned for that one, under its own rule and bounds, and a
later fresh read names it `small` when it still is.

Two rules hold for `small` alone, because its hero has no defect but its size (the review of
2026-11-11, measured in the journal and on the read of 2026-11-06):

* **The owner's own picture stays.** The owner made the picture he linked by hand in the 2025
  import the hero (2026-10-05, section 3.7) and lowered the floor to 800x300 so that it is the
  hero at a small size too (2026-10-06, section 3.7.2: "the hero count under the lane's own floor
  *rises*, and that is the point"). D48 listed the small heroes and D82 has them searched; neither
  names a move away from that picture to another row of the gallery. So a `small` site whose hero
  is the file the import links (`hero_moves.owner_linked`, the identity the D15 re-check is given
  as `owner_link_file`) is not planned and none of its rows is offered to the image roles: it is
  on `OWNER_LIST.jsonl` with the reason `OWNER_LINK_KEPT`, counted as `owner_link_kept` in
  `PLAN_SUMMARY.json`, and **the owner decides** whether such a hero may move for its size. 279 of
  the 413 `small` heroes are that picture (production, the same day: of the 433 small heroes with
  a larger live row 200 got their flag last from the import-hero waves, test id
  `import-hero/owner-2026-10-05`, 66 from `WD2/served-image`, and 167 - every one a loader's
  `hero.webp` - have no journalled flag at all). The planner knows the link from the
  read: **`read` takes `--import`**, the 2025 import's GeoJSON, joins it as the import-hero lane
  does (`import_hero.plan.join_import`: the source URL first, the folded title second; the read's
  sites carry `source_url` for it) and stores each site's link as `owner_link` beside the import
  file's sha256. A read made without it plans the four other problems as before and refuses a
  `small` site (`REFUSED: ... made without --import`). The four other problems never ask: a strip
  or an uncredited hero moves away from the owner's link as D48/D49 say.
* **Only a fresh judgement moves a small hero.** The replacement stage's `pick` of an earlier run
  is no choice for a `small` site (`chosen_by(small=)`): it was chosen against the hero of its
  day, and where it is not the hero now a later decision stands between. Measured in
  `remediation_change_log`: all 17 picks of at least 1600x900 at a `small` site of that read were
  written as the hero on 2026-10-02 (`WD2/served-image`) and lost the flag on 2026-10-06 to the
  owner's import-hero wave - among them a helmet fragment (Gevninge), a map (Ham Hill), a terrain
  model (Lambert's Castle) and a book page (Frilford). Such a row is offered to the image roles
  with the others (`why`: an earlier pick), so no `small` site is settled before they ran and
  none is left out of `check-pictures`; only their confirmed pick is planned.

**The new hero is a qualifying row**: live, judged `depicts` by a Claude check of that very file (a
served-image run's `CHECK.jsonl`/`REPLACE.jsonl`, or an image-roles check run's confirmed
`TARGETS.jsonl` pick), at least 800x300, with every credit column its licence demands; for a strip
larger than the hero, for a small hero at least 1600x900 (a row that is larger than the hero and
still below that size is refused: the move has no other purpose), for any other move not below
1600x900 where the replaced hero is not (it would make a D48 small hero). **And a chosen row**: a served check's `depicts` includes a find from the site,
a drawing and a reconstruction, so it does not say "main picture". A row becomes the hero only as a
confirmed check-run pick (the depicts role's quality, then the adversarial re-check), as the served-
image replacement stage's own `pick` ("a clear photograph of its remains before a drawing, a plan or an
object"; never at a `small` site, see above), or - unflagged sites only - as the row the page already shows. A `depicts` nobody chose is
never ranked by its pixels: `check-pictures` hands it to the image roles with the rows nobody judged.
Ranking among chosen rows: check-run pick, replacement pick, shown row, then quality, pixels,
`sort_order`/id. A hero the latest Claude check called `other_site` is not planned
(`DEFERRED_D15.jsonl`: the D15 re-check decides it first).

**Nothing is written before a review.** `plan` writes `PLANNED.jsonl` (per site the old hero, the new
one, `chosen_by`, and what the check said - a replacement answer's `basis` is recorded as
`answer_basis` with the row's `label`, because it speaks of the answer's pick, not of this row),
`PLAN_SITES.jsonl` and the owner lists, no chunk. A reviewer - the owner, or a Claude agent (D6; a
MiniMax stamp is refused) - looks at both pictures of every planned site and writes one review line per
site: `{"site_id", "new_image_id", "decision": "accept" | "veto", "by", "reason"}` (`by` is `owner` or a
Claude answer stamp, a veto names its reason). `emit --review` refuses a review that misses a site,
names another new hero or another site, and a plan changed since; it writes the chunks of the accepted
sites only - every journal row carries its review line as evidence - and `VETOED.jsonl`, the vetoed
rows in the shape `--veto` reads, for the next plan in a new run directory.

The Claude half of that review is `served_image/hero_review.py` (`export`, `check-answer`,
`import`; one question per planned site with both pictures). The question of a `small` plan names
D82, says what `small` means, and carries its own veto rule in the place of D49's: the move gains
only size, so the reviewer vetoes it when the current hero is the better main picture of the site.
D49's sentence ("do NOT veto only because the current hero is the nicer picture: the move exists
because the current hero lacks its credit") is not part of that question - it is false for a hero
whose only problem is its size, and a reviewer who followed it would accept the very move the
review exists to stop. The wording is not measured: no review of a `small` plan was answered yet,
and no calibration is run (D154). A plan of another kind is asked byte for byte what it was asked
before (pinned by `test_a_plan_of_another_kind_is_asked_what_it_was_asked_before`), so a review
exported before 2026-11-11 is imported unchanged. A site whose move the review vetoes keeps its
hero and is named in `VETOED.jsonl` with the reviewer's reason; it is not on `OWNER_LIST.jsonl`.

Measured read-only 2026-10-24 (read `df451b59`, 4,900 shown sites, 48,846 rows; verdict run
`served-image-2026-09-30`, no check run yet):

| problem | sites | planned | owner list | deferred to D15 |
|---|---:|---:|---:|---:|
| unflagged | 20 | 20 flagged (the row the page shows) | 0 | 0 |
| strip | 19 | 0 | 19 | 0 |
| hotlink (sites with live rows) | 0 | - | - | - |
| no_author | 50 | 4 moved (replacement picks) | 43 | 3 |

24 sites, 32 journal rows. The 4 D49 moves include Wanakawri, whose replacement pick is a Guaman Poma
drawing (`Idolos de los ingas.jpg`) - the review decides it. `check-pictures` offers 549 rows of the 51
unsettled sites (510 nobody judged, 39 judged `depicts` and never chosen) to the image roles; their
confirmed picks feed a second plan through `--check-run`. `SMALL_HEROES.jsonl` reproduces D48's 433: a
hero below 1600x900 at a site that holds another live row of at least 1600x900. It states the read:
it names every such hero, also the one whose site is planned for another problem or moved by the
plan. What the plan did with the `small` sites is in `PLAN_SUMMARY.json` (`by_problem.small`:
`owner_link_kept`, `owner_list`, `hero moved`, `deferred_d15`), and the ones whose hero is the
owner's own picture or that no checked row could replace are on `OWNER_LIST.jsonl`, each with its
reason.

`small`, measured offline on 2026-11-11 with the planner on the read of 2026-11-06
(`hero-moves-2026-11-06b/READ.json` with `source_url` from production and the import joined in a
scratch copy, verdict run `served-image-2026-09-30`, the veto file of `hero-moves-2026-11-06`, no
check run; nothing written):

| | sites |
|---|---:|
| D48's census list (`SMALL_HEROES.jsonl`) | 433 |
| of them planned for another problem (12 `strip`, 7 `no_author`, 1 both) | 20 |
| problem `small` | 413 |
| the hero is the owner's own picture: kept, on the owner list, not searched | 279 |
| searched | 134 |
| planned before the image roles ran | 0 (17 before the review of 2026-11-11: replacement picks, all 17 at a site that keeps the owner's picture) |
| of the 134 with a row to offer (`check-pictures`) | 119, with 594 rows (470 nobody judged, 124 `depicts` nobody chose, 0 earlier picks) |
| of the 134 without any row to offer (owner list) | 15 |

`check-pictures --veto` (the veto file of `hero-moves-2026-11-06`) printed `sites` 180 and
`pictures` 1,298 on that scratch copy: the 119 small sites and the other rest lists' 61 sites with
704 rows. **`check-pictures` takes the veto file the plan will be given** (`--veto`, the same file):
a site whose only chosen row a reviewer refused is not settled, so its other rows are offered and
the refused row is not. Without it the step saw such a site as planned and left it out, and the
plan then put it on the owner list unsearched - none of the 8 sites vetoed on 2026-11-06 was
offered (54 sites with 595 rows; with the veto 7 of the 8 have rows to offer, 109 in all). The
other rest lists of that read stay as they were (75 sites: 44 `no_author` incl. 1 with `strip`, 18
`strip`, 8 `unflagged`, 2 `hotlink`, 3 deferred to D15). 64 of the 413 small heroes are the replacement stage's own pick of 2026-09-30 and
231 were judged `depicts` by the served check: the planner does not hold a hero back for that - only
the owner's own picture is held - and the review sees both pictures and decides.

Order: after the D15 chunk was accepted and, for D49, after the D18 author backfill (A5 may give a
hero its author); always from a fresh read, with every served-image run as a verdict run, oldest
first (a later verdict on an image replaces an earlier one).

```bash
PY=./.venv/Scripts/python.exe
HM=scripts/remediation/served_image/hero_moves.py
CW=scripts/remediation/gallery_audit/chunk_writer.py
R=output/remediation/served_image/hero-moves-<date>             # the date names the journal stamp
S1=output/remediation/served_image/served-image-2026-09-30
S2=output/remediation/served_image/served-image-<date>-os47       # the D15 run, once accepted
C=output/remediation/candidate_search/candidates-<date>-heromoves
$PY $HM read --run-dir $R --import data/raw/ancient_nerds/ancient_nerds_original.geojson
#   production, read-only, once; the import (main checkout only) says which picture the owner linked
$PY $HM check-pictures --run-dir $R --verdicts-run $S1 $S2 --check-run $C [--veto V]
#   V: the veto file the plan below is given, when there is one
#   then image_roles/run.py prefilter-export / depicts-export / recheck-export (+ brief,
#   check-answer, import per stage) and write-targets on $C - section 3.7.3 and run.py's docstring
$PY $HM plan --run-dir $R --verdicts-run $S1 $S2 --check-run $C [--veto V]
#   review: one line per line of $R/PLANNED.jsonl into $R/REVIEW.jsonl (owner or a Claude agent)
$PY $HM emit --run-dir $R --review $R/REVIEW.jsonl
for step in --check --rehearse --apply --readback --rehearse-rollback; do
    $PY $CW $R/chunks/chunk-001 $step                             # one at a time
done
$PY $HM accept --run-dir $R --chunk $R/chunks/chunk-001            # read-only, 0 deviations
```

#### 3.8.2 D59 - the shown sites whose only picture is a hotlinked thumbnail (`image_roles/d59.py`)

140 sites on 2026-10-24: 131 hotlinked Commons files (119 originals on upload.wikimedia.org, 12
thumb.wikimedia.org renderings) and 9 third-party hotlinks; none has a live row. D59 knows two ends
for each: a credited Commons picture, or no hotlink.

* **The 9 third-party hotlinks** are part of the D17 population now (`population_sql`, kind
  `research`: 952 + 9 = 961 sites). A confirmed Commons picture goes in through the INSERT wave, which
  replaces the thumbnail. `null-plan` sets `thumbnail_url` to NULL (lane `d59-thumb`, rule
  `d59-thumb-null`) for a site the research found nothing for - only once the research is finished
  (`TARGETS.jsonl` written, every candidate prefiltered, every survivor judged) - and, with
  `--insert-run`, for a site whose confirmed picture the INSERT lane refused for good (the refusal of
  `INSERT_REFUSALS.jsonl`, and for `not_fetched` the fetch's own failure line, are the evidence). It
  refuses by name: a confirmed site no INSERT run claims, one whose INSERT is planned but not in
  production, one never fetched, one refused as `retired` or `d59_thumbnail_moved` (another state of
  the site: plan the INSERT again), a claim of another file than the research confirmed, and a read
  thumbnail other than the one the research saw. Re-run a transient fetch failure (the fetch is
  resumable) before `null-plan`: every recorded `not_fetched` counts as final there.
* **The 131 Commons hotlinks** get a credited row of the same file: `d59.py candidates` writes a
  candidate run whose one candidate per site is the thumbnail's own file (rendering, MIME and size from
  Commons; nothing is written before every Commons answer is in). Measured: 88 candidates; **43
  refused as below the owner floor 800x300** (Geograph uploads are 640 px wide) - they keep their
  uncredited hotlink unless the floor is lowered for this run, the owner question `outcomes` writes
  for each of them. Then the image roles' chain **without the prefilter**: the run carries `D59.json`,
  so `prefilter-export` refuses it and `depicts-export` asks the Sonnet depicts role D59 names about
  every fetched candidate (a Haiku cut must not decide a picture the page already shows); then the
  adversarial re-check and `write-targets` (the INSERT lane takes only a confirmed target), and the
  INSERT lane. `insert-claims` words a claim as a D59 first row and marks it (`decision: D59`, the
  claimed `thumbnail_url`); `insert-plan` lifts the 2026-10-05 thumbnail-only rule only for such a
  claim, only while the read still shows that thumbnail, and only for that very Commons file
  (`d59_thumbnail_moved`, `d59_not_the_thumbnail_file`, `d59_not_a_hotlink` otherwise).
  `outcomes` writes `D59_OUTCOMES.jsonl` (per site: the research's outcome and, with `--insert-run`,
  the INSERT's state) and `D59_OWNER_LIST.jsonl` (every site that keeps its uncredited hotlink, with
  the reason; rewritten by each call, a statement about the run as it stands).

```bash
PY=./.venv/Scripts/python.exe
D59=scripts/remediation/image_roles/d59.py
RUN=scripts/remediation/image_roles/run.py
C=output/remediation/candidate_search/candidates-<date>-d59
I=output/remediation/import_hero/insert-<date>-d59
$PY $D59 candidates --run-dir $C                                  # production read-only + Commons
$PY $RUN pictures --run-dir $C                                    # never `search` on this run
#   depicts-export (no prefilter on a D59 run), recheck-export rounds and write-targets on $C (run.py)
$PY scripts/remediation/candidate_search/judge_run.py insert-claims --run-dir $C --insert-run $I
$PY scripts/remediation/import_hero/run.py read --run-dir $I
$PY scripts/remediation/import_hero/run.py fetch --run-dir $I --root $OFFSITE --target insert --min-width 800 --min-height 300
$PY scripts/remediation/import_hero/run.py insert-plan --run-dir $I
$PY scripts/remediation/import_hero/run.py transfer --run-dir $I --root $OFFSITE   # the files, before the first --apply
#   insert_writer.py's five steps per chunk, then insert-accept and `served` (section 3.7, "The INSERT waves")
$PY $D59 outcomes --run-dir $C --insert-run $I                    # the per-site outcome + owner list
# the third-party ones, after the D17 research run(s) wrote their targets and their INSERT waves ran:
N=output/remediation/d59/d59-thumb-<date>
$PY $D59 null-read --run-dir $N
$PY $D59 null-plan --run-dir $N --research-run <the D17 candidate run(s)> --insert-run <their INSERT run(s)>
#   chunk_writer.py's five steps on $N/chunks/chunk-001, then:
$PY $D59 null-accept --run-dir $N --chunk $N/chunks/chunk-001
```

#### 3.8.3 Gap 1 - the lost MiniMax-pool renderings (`candidate_search/repicture.py`)

The 5,756 renderings of `candidates-2026-10-06/pictures` are gone (0 files on 2026-10-24; the worktree
that held them was removed). `repicture.py` fetches exactly the pictures a step needs again, into the
names `pool.picture_path` reads, through the lane's Commons transport (project User-Agent, one request
a second per host; a 429 or 5xx stops the run, a gone address is recorded), and accepts only a Commons
rendering of the lane's 1280 px width with a still-picture `Content-Type` that Pillow decodes. The
manifest `REPICTURE_<need>.jsonl` in the old run names every needed picture (`fetched`, `present`,
`gone`, `refused`); the command exits 1 while one is not on disk. A stopped run writes the lines it
has and a last `stopped` line (the error, the picture it stopped on, `not_asked`), so the manifest
always describes the disk; run the same command again to continue. Measured needs (dry runs):
`recheck` 224, `credit` 33, `calibration` 150 (one live test fetched the 33 credit pictures into a
scratch copy in 59 s, all accepted); `pool` 3,810 (optional: the D17 search re-finds those sites).
The calibration's adjudication sample is drawn without looking at the disk
(`calibrate.adjudication_sample`), and `gold` refuses while a drawn picture is missing.

```bash
OLD=output/remediation/candidate_search/candidates-2026-10-06
RP=scripts/remediation/candidate_search/repicture.py
$PY $RP --old-run $OLD --need recheck --run-dir <D17 run C> --served-run <served-image run with a fresh READ.json>
$PY $RP --old-run $OLD --need credit --sites <credit_refusals out>/CREDIT_SITES_CLAUDE.txt
$PY $RP --old-run $OLD --need calibration --calibration-dir <sealed D> --read <fresh READ.json>
#   each takes --dry-run to count what is missing without fetching
```

#### 3.8.4 Gap 3 - the re-check's role and the image calibration

Every image hero re-check (D15's `served_image/vision.RECHECK_ROLE`, D17 C3 `hero_recheck.SPEC`, the
D10 re-check of the MiniMax picks) binds to the shared role `adversarial`, registered to Sonnet 5.5
high since D36. Under D45/D51 it stays there for the image lane and is calibrated in `image-roles-v1`;
only a failure moves it up one tier (a registry edit, which voids the seal: seal a new directory).
The failed tier move of `teaser-2026-10-10` (agreement 0.7907) is the card lane's: that lane gets a
role of its own (`card_adversarial`), and adding it leaves the image seal standing, because the seal
binds each image role's own registry entry (`role_sha256`), not the registry file
(`tests/remediation/test_image_recheck_binding.py`). A probe seal into a scratch directory on
2026-10-24 succeeded (`adversarial` = Sonnet high, `role_sha256 b4d1c5aa...`). The lane exports do not
check the calibration verdict themselves: the order seal, gold, answers, `evaluate` before the first
lane answer is the runbook's.

```bash
CAL=scripts/remediation/image_roles/calibrate.py
D=output/remediation/calibration/image-roles-v1
$PY $CAL seal --dir $D                                            # before any case is chosen
$PY $RP --old-run $OLD --need calibration --calibration-dir $D --read <fresh READ.json>
$PY $CAL gold --dir $D --read <fresh READ.json> \
    --c1-dir output/remediation/gallery_audit/calibration-2026-09-25-opus \
    --labels tests/remediation/fixtures/gallery_labels_652.jsonl \
    --import-geojson <the 2025 import geojson> \
    --served-run output/remediation/served_image/served-image-2026-09-30 \
    --pool-run $OLD --population <D17 run>/POPULATION.jsonl \
    --identity-gold <5 known wrong + 20 known good links> \
    --wiki-cache output/remediation/final-2026-10-08/wiki_cache \
    --exclude-heroes <os47 run>/OTHER_SITE_HEROES.jsonl \
    --insert-root output/remediation/import_hero
for role in image_prefilter image_depicts pilot_judge adversarial web_verifier; do
    $PY $CAL export --dir $D --role $role --handoff output/remediation/handoff/image-cal-$role
done
#   the agents answer (run.py brief / check-answer / import --run-dir $D with the role's stage:
#   image-prefilter, image-depicts-calibration, image-adjudicate, image-recheck, identity-verify);
#   the pilot judge's adjudication before the depicts and adversarial evaluation
for role in image_prefilter image_depicts adversarial web_verifier; do
    $PY $CAL evaluate --dir $D --role $role                       # exit 1 = failed, tier move named
done
```

**The pilot judge's adjudication (fixed 2026-10-25).** The sample holds no case in the role
`pilot_judge`: the 150 MiniMax-pool candidates it adjudicates are depicts cases (role `image_depicts`,
group `adjudicated`, `truth` null), so `export --role pilot_judge` refused "the sample holds no case
for role pilot_judge" while it selected by role. It now takes exactly those depicts cases
(`calibrate.cases_for`; the 50 re-check cases drawn from them, `rck-adj-*`, stay the re-check's) into
the stage `image-adjudicate`: the depicts prompt and answer shape, plus the candidate's Commons file
and the order to research each candidate on the web (`ADJUDICATE_PROMPT`, prompt id
`image-adjudicate-v1`), and `check-answer`/`import` refuse a note that names no URL
(`parse_adjudication`). On `image-roles-v1` that is 129 questions (one per site) in 22 batches, the
same picture bytes the depicts role saw. `import` writes `$D/ADJUDICATE.jsonl` (every answer recorded
as `pilot_judge:<batch>` in Opus's stamp, nothing answered before the sample was fixed). The depicts
role is **not** asked again: its 344 answers (handoff `image-cal-image_depicts`, 449 candidates, every
adjudicated one included) are imported as they are, and `evaluate --role image_depicts` takes the
adjudication as the truth of the 150 (false-`depicts` rate and precision); `evaluate --role
adversarial` takes it for the 50 `rck-adj-*` cases. Both refuse while `ADJUDICATE.jsonl` is missing
("import the stage first"), and write no verdict.

```bash
H=output/remediation/handoff/image-cal-pilot_judge
$PY $CAL export --dir $D --role pilot_judge --handoff $H            # 129 questions, 22 batches
$PY scripts/remediation/image_roles/run.py brief --run-dir $D --handoff $H --stage image-adjudicate --batch-id dep-0001
#   one Opus xhigh agent per batch (dep-0001 .. dep-0022), each given its brief
$PY scripts/remediation/opus_handoff.py validate --dir $H
$PY scripts/remediation/image_roles/run.py import --run-dir $D --handoff $H --stage image-adjudicate   # -> $D/ADJUDICATE.jsonl
$PY scripts/remediation/image_roles/run.py import --run-dir $D --handoff output/remediation/handoff/image-cal-image_depicts --stage image-depicts-calibration
$PY $CAL evaluate --dir $D --role image_depicts
$PY $CAL evaluate --dir $D --role adversarial                     # after image-recheck is imported
```

#### 3.8.5 D103 - the re-test one tier up (`image-roles-v2`, 2026-11-06)

`image-roles-v1` failed three slots on 2026-10-25 (04:49 UTC): `image_prefilter` on Haiku low (photo
agreement 0.9167 of 0.92, depicts-capable recall 0.9265 of 0.98), `image_depicts` on Sonnet medium
(sensitivity 0.7267, precision 0.843, false depicts 0.1116 of at most 0.03, 25 foreign rows called
depicts) and `adversarial` on Sonnet high (agreement 0.86 of 0.95); `web_verifier` passed (23/23).
Owner decision D103 (2026-11-06): re-test one tier up. Applied in `roles.py`:

* `image_prefilter` -> Sonnet low and `image_depicts` -> Opus medium: tier moves copied from the
  verdicts into `APPLIED_ESCALATIONS` (both roles answer the image lanes only).
* The re-check: `adversarial` is shared (WD5, identity), so under D45 it stays on Sonnet and the image
  lane gets `image_adversarial` (Opus high), a new role that settles the move
  (`SETTLED_TIER_MOVES`, as `card_adversarial` and `wc_web_verifier` did). `served_image/vision.RECHECK_ROLE`
  and `hero_recheck.SPEC` bind to it; `web_rules` classifies it as a verifier. The calibration keeps
  its slot name `adversarial`; `calibrate.slot_role` names the role that answers it, and a seal binds
  the slot to that role (`role` in `role_registry`).

`calibrate.py reseal --from <old> --dir <new>` seals only the failed slots again, beside the old
directory, with the same threshold numbers and the old GOLD.jsonl/JOBS.jsonl byte for byte (refused
unless each failed slot's role stands where its verdict's tier move pointed, and unless the pilot
judge's registry entry is the one that adjudicated). The pilot judge is not asked again: `evaluate`
takes the old directory's `ADJUDICATE.jsonl` as the truth, read under the old seal and gold. A slot
that fails at Opus is held (`held`, no tier move): the owner decides; it is not escalated.

```bash
D2=output/remediation/calibration/image-roles-v2
$PY $CAL reseal --from $D --dir $D2      # thresholds 7f6fa3ca..., gold edd21357... (= v1's)
for role in image_prefilter image_depicts adversarial; do
    $PY $CAL export --dir $D2 --role $role --handoff output/remediation/handoff/image-cal2-$role
done
#   5 prefilter questions (300 pictures, Sonnet), 344 depicts questions in 58 batches (449 candidates,
#   Opus), 200 re-check questions in 17 batches (Opus, web) - the questions' sha256 are v1's.
#   Briefs: output/remediation/handoff/image-cal2-<role>-briefs/<batch>.txt (run.py brief).
$PY scripts/remediation/image_roles/run.py import --run-dir $D2 --handoff output/remediation/handoff/image-cal2-image_prefilter --stage image-prefilter
$PY scripts/remediation/image_roles/run.py import --run-dir $D2 --handoff output/remediation/handoff/image-cal2-image_depicts --stage image-depicts-calibration
$PY scripts/remediation/image_roles/run.py import --run-dir $D2 --handoff output/remediation/handoff/image-cal2-adversarial --stage image-recheck --round 1
for role in image_prefilter image_depicts adversarial; do $PY $CAL evaluate --dir $D2 --role $role; done
```

#### 3.8.6 D116-D119 - the museum rule, the prefilter probe and the clean gold (`image-roles-v3`, 2026-11-06)

Owner answers of 2026-11-06 evening to the image-roles-v2 report:

* **D116 (museum pieces):** a genuine part of the site now in a museum (the Ishtar Gate in Berlin)
  shows the site. v1 contradicted itself: its depicts terms counted "an object found at this site",
  its judge line called every museum object `other_site`, and the 2026-09-19 labels called the
  Ishtar Gate in Berlin a foreign place. Now one rule in both places: the depicts prompt
  (`image-depicts-v2`: verdict terms and judge line) and the re-check (`served-check-v3`,
  `vision._VERDICT_TERMS_D116`, `CHECK_PROMPT_V3`; `hero_recheck.PROMPT_ID` and D15's re-check bound
  to it until D127's `served-check-v4`, section 3.8.7). A museum object that nothing in the picture ties to the site stays `other_site`. The first
  check's frozen prompt (`served-check-v1`) and `served-check-v2` keep their text: their recorded
  questions are read back against it.
* **D118 (prefilter at Opus first):** `image_roles/prefilter_probe.py` asks v2's five prefilter
  questions (300 pictures, byte for byte) of Opus as a candidate-model trial (`--candidate-model
  claude-opus-5-5`; `stage.brief`/`stage.import_answers` take `candidate_model`), measured against
  v2's gold beside Sonnet's answers, with the 44 cases Sonnet failed listed one by one. The tier
  move v2 named (Sonnet -> Opus) is applied only on that evidence; the prefilter is then measured on
  its own clean gold (`image-roles-v3p`).
* **D117 (clean gold):** `image_roles/clean_gold.py` - module docstring for the strata and the
  order. Thresholds and pins (prompt texts strict, module files recorded) sealed before the draw;
  the draw (no truth) logged before the first label; two Opus xhigh labellers (`pilot_judge`, stages
  `image-gold-label-a|b`, each its own handoff and agent names) and a third (`-c`) on the binary
  disputes only; the majority is the truth; 30 labels checked by the orchestrator against the
  pictures (`SPOTCHECK.jsonl`, an override only with its note); `fix` writes GOLD.jsonl/JOBS.jsonl
  and draws the 200 re-check cases (100 depicting, 100 not, stratified by group) from the labelled
  ones. A drawn case whose picture Commons does not serve at 1280 px is voided before the labels,
  with its reason (`void`; a case on disk is never voided).
* **D119 (wrong site):** `false_depicts_max` 0.02 (was 0.03), no zero-tolerance foreign rule
  (`every_foreign_not_depicts` false); the other thresholds as before.

```bash
CG=scripts/remediation/image_roles/clean_gold.py
D3=output/remediation/calibration/image-roles-v3
$PY scripts/remediation/served_image/run.py read --run-dir output/remediation/calibration/image-roles-v3-inputs
$PY $CG seal --dir $D3 --kind depicts
$PY $CG draw --dir $D3 --read output/remediation/calibration/image-roles-v3-inputs/READ.json     --wiki-cache output/remediation/final-2026-10-08/wiki_cache     --pool-run output/remediation/candidate_search/candidates-2026-10-06     --exclude-gold output/remediation/calibration/image-roles-v1/GOLD.jsonl     --exclude-heroes output/remediation/calibration/image-roles-v1-inputs/OTHER_SITE_HEROES.jsonl     --insert-root output/remediation/import_hero
$PY scripts/remediation/candidate_search/repicture.py --old-run output/remediation/candidate_search/candidates-2026-10-06     --need gold --calibration-dir $D3                    # -> REPICTURE_gold-image-roles-v3.jsonl
$PY $CG void --dir $D3 --case <id> --reason "<why it cannot be shown>"   # only a picture not served
for w in a b; do $PY $CG label-export --dir $D3 --labeller $w --handoff output/remediation/handoff/image-gold3-label-$w; done
#   one Opus xhigh agent per batch and labeller (run.py brief --stage image-gold-label-<w>), then
#   run.py import --run-dir $D3 --handoff ... --stage image-gold-label-<w>
$PY $CG disputes --dir $D3
$PY $CG label-export --dir $D3 --labeller c --handoff output/remediation/handoff/image-gold3-label-c
$PY $CG spotcheck --dir $D3          # the orchestrator writes $D3/SPOTCHECK.jsonl
$PY $CG fix --dir $D3
for role in image_depicts adversarial; do $PY $CG export --dir $D3 --role $role --handoff output/remediation/handoff/image-cal3-$role; done
$PY $CG evaluate --dir $D3 --role image_depicts; $PY $CG disagreements --dir $D3 --role image_depicts
```

**D118 applied (2026-11-07).** The probe (`calibration/prefilter-probe-d118/PROBE.json`, 5 Opus
answers on v2's 300 pictures): photo agreement 0.9267 (Sonnet 0.9033, threshold 0.92),
depicts-capable recall 0.9167 (Sonnet 0.848, threshold 0.98); Opus fixed 16 of Sonnet's 44 failed
pictures and broke 2. 10 of its 17 recall drops are pictures of a surviving kind it judged not
usable (a park sign, a 640x114 panorama strip, a blurred slide, banknotes), which v2's kind gold
(kinds only, the gold D117 replaces) cannot label. The tier move v2 named (Sonnet -> Opus, effort
low) is applied in `roles.py`, and the prefilter is measured on its own clean kind gold, labelled
with `usable` too:

```bash
D3P=output/remediation/calibration/image-roles-v3p
$PY $CG seal --dir $D3P --kind kind          # after the move: its registry entry is Opus
$PY $CG draw --dir $D3P --read output/remediation/calibration/image-roles-v3-inputs/READ.json     --wiki-cache output/remediation/final-2026-10-08/wiki_cache     --pool-run output/remediation/candidate_search/candidates-2026-10-06     --exclude-gold output/remediation/calibration/image-roles-v1/GOLD.jsonl $D3/DRAW.jsonl     --exclude-heroes output/remediation/calibration/image-roles-v1-inputs/OTHER_SITE_HEROES.jsonl     --insert-root output/remediation/import_hero
$PY scripts/remediation/candidate_search/repicture.py --old-run output/remediation/candidate_search/candidates-2026-10-06     --need gold --calibration-dir $D3P
for w in a b; do $PY $CG label-export --dir $D3P --labeller $w --handoff output/remediation/handoff/image-kind3-label-$w; done
# then as for $D3: disputes, label c, spotcheck, fix, export --role image_prefilter, evaluate
```

#### 3.8.7 The four code gaps of the lane scouts (2026-11-11): D127 in the re-check, part F in a stage run, the next candidate, the D17 outcome list

**The re-check asks `served-check-v4` (D127).** `served-check-v3` counted every "object of this site
in a museum"; on the clean gold that was 11 of the re-check's 15 real errors in 200 cases. v4
(`vision._VERDICT_TERMS_D127`, `CHECK_PROMPT_V4`) keeps D116 for an architectural part (a gate, a
wall, a frieze, a relief, a mosaic, a sculpture: always the site) and lets a loose find (a coin, a
vessel, a tool, a figurine, a tablet, a stele or milestone on its own) count only when the picture
itself shows where it comes from - a label, a caption, an inscription naming the site; what only the
file page, its categories or a catalogue say does not count, and such a find is `region_or_type`.
Both re-checks ask it: D15's check stage and the hero re-check (`vision.RECHECK_PROMPT_ID`,
`hero_recheck.PROMPT_ID`). The replace prompt (`served-replace-v2`) is unchanged.

How a version moves, so that a recorded round stays what it was:

* a version's text never changes (`RECHECK_PROMPTS`, each sha256 pinned in
  `test_served_image_recheck.py`); a changed rule is a new id beside the old ones;
* a D15 question records the version it asks (`recheck_prompt_id` in `QUESTIONS_CHECK.jsonl`) and
  its import renders it from that version's text - so a check stage exported under v3 is answered
  and imported under this code as v3 (a question without the key was exported before v4 and asked
  v3, `RECHECK_PROMPT_UNNAMED`); a version the code does not hold is refused by name;
* a hero re-check round records the exact text of every question and its version in
  `EXPORT_RECHECK_NN.json`; its import stamps that recorded version on the rows
  (`stage.import_answers`), not the code's of the day.

The sealed calibrations (`image-roles-v3`) pin v3's text, which is unchanged; no calibration is run
on v4 (D154). `clean_gold.prompt_pins` still names v3: a new clean gold would have to pin the
version its re-check questions ask first.

**Part F in a D17 stage run.** The D10 re-check of the heroes MiniMax picked runs in the first
stage's run directory, whose candidates come from a fresh search and not from the old pool. Two
refusals assumed a pool run and are narrowed to what the output needs:

* `denied` refuses an old `depicts` Claude has not judged only when it is a **live hero** of the
  read (`pool.denied_pairs`): the denial names live heroes only, and a stage's own search need not
  find an old file again. A live hero that is an old target still needs its re-check row.
* `pool-picks` leaves out, by name, an old target whose rendering the re-download recorded as `gone`
  or `refused` (`repicture.unobtainable` over `OLD/REPICTURE_recheck.jsonl`) **and** that no page
  serves - Qasr Qaroun Temple (`3ac3c796`): the site shows nothing, its old target is stored at
  960 px, a width the lane does not show. It writes them beside the picks
  (`<out>_LEFT_OUT.jsonl`, also when empty) and prints them. A live hero without a rendering, and
  any missing rendering the re-download has not given up on, still stop the step.
* `pool-picks` does not ask again a target this run's re-check holds a row for (the stage
  re-checked it as its own pick, or an earlier pool round did): it is named in the same file with
  that verdict, which `denied` reads. One candidate judged twice with two verdicts would stop every
  later step of the run (`targets.judged_by_recheck`).

**The next candidate after a final INSERT refusal.** A confirmed pick can fail at the INSERT lane
for a reason that lies in the file: `not_fetched` with its line in `FETCH_FAILURES.jsonl` (a credit
the licence demands and the file lacks, an original below the floor, an upscale, a file type) or
`already_holds_the_file` (`d59.FILE_REFUSALS`). The site then goes on with its next-ranked `depicts`
exactly as after a rejection by the re-check (`targets.pick_round`); a refusal that speaks of the
site (`retired`, `d59_thumbnail_moved`, ...) passes nothing over. After the wave's `insert-plan`
and before `prune-pictures`:

```bash
$PY $RUN recheck-export --run-dir $C --handoff <H>-rckN --insert-run $I   # REFUSED "no site waits" = nothing to retry
#   the round's agents, then: run.py import --run-dir $C --handoff <H>-rckN --stage image-recheck --round N
$PY $RUN write-targets  --run-dir $C --insert-run $I    # TARGETS.jsonl again: the next pick, or no line
#   then a new INSERT run (<I>b) for the sites that have a new target, from the target check on
```

From the first retry on, every `recheck-export` and `write-targets` of the run names every INSERT
run of it, **in the order they ran**: `TARGETS.jsonl` is the list of picks the INSERT lane has still
to try, written again by each call, and a call without the runs would name the refused file once
more (the INSERT lane would refuse it again; `d59.insert_state` refuses the mixed state by name).
`null-plan` empties no third-party thumbnail while a `depicts` of the site is untried
(`REFUSED: ... the site's next depicts '<file>' is not tried yet`).

What the INSERT lane's records say about a pick is read by three rules (review of 2026-11-11,
`d59.claim_state`, `claim_answer`, `refused_picks`):

* **A `not_fetched` lies in the file only by the fetch's own word.** The fetch writes every failure
  into `FETCH_FAILURES.jsonl` in one form - its refusals of the file and a download that got no
  answer alike. `d59.FILE_FAILURES` lists the wordings that refuse the file (a credit the licence
  demands, a size below the floor, an upscale, a file over the byte limit, a file type, a name the
  file system refuses, a file Commons does not host; `test_d59_thumbnails.py` reads each out of
  `fetch.py` and the downloader). Every other line (`Commons answered no imageinfo`, `no response`,
  `HTTP <status>`, `not an image`, `exists and is never overwritten`, an OS error) is a claim the
  run left open: its state is `not_planned` with `... fetch it again in a new INSERT run`, it
  passes no pick over, and `null-plan` refuses the site by name. The retry is a new INSERT run
  from the target check; the pick is still in `TARGETS.jsonl`.
* **The runs that claim one file answer together.** A later run is the retry of an earlier one (a
  new run after a refusal that speaks of the site, after a fetch that got no answer, or after a run
  whose write stopped at a guard). A run that plans the row answers; otherwise the last run named
  does. So a file one run refused and a later run wrote is live and is not passed over, and a
  second wave that claims again a site the first refused as `d59_thumbnail_moved` or
  `no_row_at_all` is no conflict.
* **A target line that is gone proves nothing.** After `write-targets --insert-run` a refused site
  has no line in `TARGETS.jsonl`; its outcome is `insert_refused`, not `none_confirmed`.
  `null-plan`, `research-outcomes` and `outcomes` read the refusal of every such pick in the INSERT
  runs they are given and refuse without it (`REFUSED: ... TARGETS.jsonl does not name '<file>', a
  depicts of the site no INSERT run given refused for a reason that lies in the file`): name every
  INSERT run of the stage. The NULL's journal row carries each refusal with the fetch's own line,
  under `insert_refused:<reason>`.

**The outcome list of a D17 run.** `d59.py research-outcomes` is `outcomes` for a D17 research run:

```bash
$PY $D59 research-outcomes --run-dir $C --insert-run $I [<I>b ...]    # after the stage's last INSERT wave
```

It writes `D17_OUTCOMES.jsonl` (one line per site: `target`, `no_candidate`, `none_confirmed` or
`insert_refused`, the counts, and for a target the INSERT's state) and `D17_OWNER_LIST.jsonl`: every
site the run leaves without a picture, with the reason - the search's refusal, the counts of what
was judged (a candidate left out of the depicts stage is counted as never judged), the INSERT
lane's refusal with the fetch's own reason, or a confirmed file no run wrote. The INSERT lane's
reason stays on the list after the targets were written again: an `insert_refused` site reads `the
INSERT lane refused the confirmed file '<file>': <reason> (<the fetch's line>); no other candidate
was confirmed (...)`, and a site whose next pick is not written names the picks refused before it
(`...; before it the INSERT lane refused '<file>': ...`). A site is off the list only when an
INSERT run plans its row. Like `outcomes` it is rewritten by every call and refused while the
targets are not written, a candidate still waits for an answer, or a dropped pick's refusal is in
no INSERT run named.

`owner_list_final.py` reads the image lanes' lists by glob (`RUN_LISTS`): every
`candidate_search/*/D17_OWNER_LIST.jsonl` (topic `image-research-none`, open while the site has no
live image row), every `candidate_search/*/D59_OWNER_LIST.jsonl` (`image-hotlink-uncredited`, open
while the site shows only its thumbnail) and the last `served_image/hero-moves-*/OWNER_LIST.jsonl`
(`hero-problem-kept`; each plan lists the whole population, so earlier ones are registered and not
read). A hero row is open while the site still measures one of the problems it names
(`hero_moves.problems_of` on today's production row) and names only those: the plan states its
read, and a later D15 swap, INSERT wave or credit repair sets the row aside (`hero-moves:
superseded`; measured 2026-11-11 on `hero-moves-2026-11-06b`: 72 rows, 68 open, 4 `no_author`
answered since). A `small` row (D82) is open while the hero is below 1600x900 beside a larger live
row (`hero_larger` of the production read) and the site measures none of the four other problems;
its reason is the plan's: the hero is the owner's own picture, or what each other row lacks. Every shown site without any picture has to carry a research row: the report names the ones
without (`image_none_unresearched`) and `build --final` refuses them, as it refuses a lane without
any list.

#### 3.8.8 The campaign of 2026-12-21: the site review's pictures, the wider search, the disk

The commands in order are in `output/remediation/final-2026-12-21/drivers/images/PLAYBOOK.md`.

* **The site review's pictures** (`served_image/review.py`). `run.py derive-review` turns the
  pictures the review called wrong or unclear into the input of the D15 chain; the new population
  `review` asks the re-check's prompt. A picture is replaced or removed only when both verdicts say
  it is not this site (`vision.review_result`); one the review could only call unclear and the
  re-check denies is `unsettled` until `derive-second` has asked again. A region view that is the
  owner's own 2025 link stays and is listed. `review-outcomes` writes the closing rows. The other
  pictures of such a site are judged twice too: `export-confirm` hands the replacement question to
  a second agent, and `plan._twice_denied` acts only on what both say (`chunks/STAYS.jsonl` lists
  the rows that stay by name). A finding is asked once over all runs (`review.asked_before`; for the
  heroes of D15 `review.old_verdicts`), and a site whose identity the review doubts waits
  (`review.identity_open`) - unless the picture is the only part of another place: then its outcome
  closes the identity finding too.
* **The search** (`candidate_search/search.py`): the geotag route runs for every point, sourced or
  not (the reason says which); up to 6 names of the item in its aliases and other languages; the
  lead and page images of up to 8 other Wikipedias.
* **The replace prompt** is `served-replace-v3` (D127's rule on loose finds). A question that names
  no version is read as v2.
* **The disk.** `image_roles/run.py prune-handoff` deletes the pictures of an imported stage,
  `served_image/run.py prune-pictures` those of a planned replacement; a third D17 stage downloads
  nothing while two still hold pictures; an export writes each picture as it reads it.

---

## 4. Tests and the mutation sweep

* `tests/remediation/test_served_image.py` - the read, the pre-check (written once, pinned by the
  check export), Commons (what a picture is, no rendering taken for the original), both stages,
  the thumbnail repair, the candidates (still pictures, unserved renderings listed), the plan
  (other sites out of a replaced gallery), the acceptance.
* `tests/remediation/test_import_hero.py` - the import is read with its keys, the join (URL first,
  folded title second, ambiguity kept), every rule `ih1`-`ih5`, both refusals by name, the fetch
  manifest's whole `imageinfo` answer, `may_empty` (a site that shows nothing today is named, a site
  with a live image never is), the chunk writer's five steps, and the acceptance's three questions
  including the thumbnail that names the old row and the hidden row that a thumbnail alone does not
  excuse.
* `tests/remediation/test_import_hero_insert.py` - the insert plan's refusals (`no_row_at_all`,
  `not_fetched`, `already_holds_the_file`), the statement's five guards and three invariants, the
  journal read back from the row it created, the reversal's DELETE naming the triple the lane wrote,
  the lint's two shapes, and the acceptance.
* `tests/remediation/test_import_hero_slug_match.py` - a Commons slug that differs from the file's
  title: the plan finds the row through the resolved upload URL, the insert plan refuses it by name,
  `ih4` names the row the site serves, and the acceptance takes the same identity.
* `tests/remediation/test_scope_review.py` - the funnel, the answers (a site carries no quotes,
  the copies of Wikipedia), the rounds (in order, never empty, three asks at one premise, a moved
  entry asked again) and their quote check, the plan's guards (the latest answer decides), the
  waves, the wave lane and its read-back.
* `tests/remediation/test_t11.py` - T11's quotes of `dates.py` stand in `dates.py`.
* `tests/remediation/test_mechanical.py` - the scope-review wave runs through every generic lane
  test (`ALL_LANES`: apply, commit states, read-back, probes, identity) with a fabricated plan.
* `tests/pipeline/test_e3_oceania.py`, `tests/remediation/test_mechanical_scope.py` - section 1.
* `tests/pipeline/test_scope_label_rule.py` - section 1b, the label rule.
* `tests/remediation/test_scope_unretire.py` - the label SQL in SQLite, the un-retire lane, its
  invariant (every branch, in SQLite), the planner and its waves (section 2.2);
  `tests/remediation/test_disputes.py`, `test_wc.py`, `test_wc_list.py` - the D50 sites in the
  dispute screen and lane E.
* `scripts/remediation/mechanical/mutation_sweep.py d58 d50` - the D58/D50 guards (`D58_CASES`);
  `mutation_sweep.py "d57 unretire" "d57 indexnow"` - the D57 class of the un-retire (planner,
  invariant, premise, the delivered wave's text) and IndexNow's removed pages
  (`D57_GO_LIVE_CASES`, 33 cases; `tests/pipeline/test_indexnow.py` runs the statement in SQLite);
  `mutation_sweep.py "d50 clear" d84` - what the D50 wave needs since 2026-11-11
  (`D50_UNRETIRE_CASES`, 37 cases: the card clear of O17, the `country-d84-<wave>` lane, the un-retire's
  D84 gate; tests in `test_mechanical_teaser.py`, `test_mechanical_country_d84.py`,
  `test_scope_unretire.py`);
  `scripts/remediation/identity/mutation_sweep.py d58`, `mutation_sweep_b.py d58` - the D20
  window and question; `mechanical/mutation_sweep.py x13` - Islamic Europe asked and retired like
  any European site; `mutation_sweep_b.py moved` and `identity/mutation_sweep.py footpath` - a
  decided site asked again after its entry moved (below); `scripts/remediation/phase3/mutation_sweep.py` labels `wc cli`,
  `enrich disputes` - the D50 exemptions of lane WC/E.
* `tests/remediation/test_hero_moves.py` - D48/D49: the four problems, what qualifies a hero (never
  a new small hero), that a hero is a chosen row (never a `depicts` ranked by its pixels), the
  ranking, the D15 deferral, vetoes, the check population (unjudged and unchosen rows), the review
  `emit` requires, the write order, the small heroes, the acceptance. D82: `small` as a problem of
  its own, named only alone, replaced only by a confirmed check-run pick of at least 1600x900 under
  `d82-hero` (never by an earlier replacement pick, which goes to the image roles), never where the
  hero is the owner's own picture, the read's `--import` join, its check population (which knows
  the veto the plan is given);
  `tests/remediation/test_hero_review.py` - the question of a `small` plan (its own veto rule in
  the place of D49's) and the unchanged question of every other plan
  (`scripts/remediation/image_roles/mutation_sweep.py "img a6"`,
  `scripts/remediation/mechanical/mutation_sweep.py "d25-owner: a6"`).
* `tests/remediation/test_d59_thumbnails.py` - D59: both populations, the one candidate and its
  refusals, the claims' wording and marker, the INSERT plan's lift, the NULL plan (a finished research
  or a final INSERT refusal, never a site whose INSERT has not ended), the D59 run's way past the
  prefilter, the per-site outcomes and owner list, the write order.
* `tests/remediation/test_repicture.py` - gap 1: the needs, the fetch's acceptance, the manifest (also
  of a stopped run), the draw that does not look at the disk.
* `tests/remediation/test_image_recheck_binding.py` - gap 3: the re-check's role and the seal.
* `scripts/remediation/image_roles/mutation_sweep.py` - the image lanes' sweep; the close-out added
  90 cases (`CLOSEOUT_CASES`, labels `img d48`, `img d48 review`, `img d49`, `img d59`,
  `img d59 outcomes`, `img gap1`, `img gap3`, and `img d17` for the empty thumbnail the INSERT plan
  keeps as the empty string). Last full run 2026-10-24, after the review fixes:
  320 image cases, 320 fired; `mechanical/mutation_sweep.py wd2` (114 of 114 fired on the first
  close-out build) was not re-run, because none of its targets changed. The pilot judge's
  adjudication (2026-10-25, section 3.8.4) added ten `img cal:` cases and re-anchored two (`the kind
  gold has no error`, which had drifted since the C1-pass fix and counted 0, and `an answer before
  the sample is refused`, which the adjudication's own `answered_at` guard doubled): `img cal:` 36 of
  36 fired, and the 13 other cases on `calibrate.py` and `depicts.py` 13 of 13; 333 image cases in all.
* `scripts/remediation/mechanical/mutation_sweep.py wd2` - every WD2 guard removed one at a time
  must turn its named test red (the group `WD2_CASES`, 84 cases; the last run's output is
  `output/remediation/mechanical/evidence/23_mutation_sweep_wd2.txt`). It rewrites the source
  files in place and restores them: run it on an otherwise idle worktree.
* The staged D57 sites (2026-11-10): `tests/remediation/test_candidate_routes.py` (the research
  reads one only when its list names it; the credit lane never) and
  `tests/remediation/test_import_hero_insert.py`, `TestAStagedD57Site` (the read's predicate run in
  SQLite; and the whole path from the read's own statements, run in SQLite behind
  `persist_verdicts.read_rows`: `read` holds a staged site of production and marks it, `insert-plan`
  plans its row and refuses another retired site, `insert-accept` accepts it with no connection
  opened) and `tests/remediation/test_import_hero.py`, `TestAStagedD57SiteIsOutsideTheImportsJoin`
  (the join, `plan`, `fetch` over a read without claims, `fetch --start`, and the refusal of a read
  without the `staged` column); `mechanical/mutation_sweep.py "wd2 d57"`: 16 cases, 16 fired
  (2026-11-11).
* The files of an INSERT wave (2026-11-11): `tests/remediation/test_import_hero_transfer.py` - the
  wave's files and the three refusals before anything is sent (a name that cannot travel, a name a
  row of the site holds, an offsite file missing, in another case or at another byte count), the
  transfer against a VPS of two directories (other bytes never overwritten, a file that arrived not
  sent twice, a file that arrives wrong, the rehearsal's scratch directory, the record written
  once), the real transport's command lines (the container question with the names on stdin, the
  tar's sha256 before the unpack, the one path prefix that is ever removed; the hash script and the
  `tar -k` unpack are run through a local `sh` and GNU tar where they exist, skipped by name
  otherwise), `served`, the merge's outcome table and its copy, and `fetch` refusing the offsite
  root. `mechanical/mutation_sweep.py "wd2 transfer"`: 42 cases, 42 fired (2026-11-11). Not
  covered offline: ssh and scp themselves - the section 3.7 measurement of 2026-11-11 is their
  proof.
* The four gaps of section 3.8.7 (2026-11-11): `test_served_image_recheck.py` (D127's terms, the
  pinned text of every re-check version, a question rendered in the version it recorded, a check
  stage exported before v4 imported as v3), `test_image_roles.py` (the hero re-check's text is its
  version's, an import stamps the exported version, a pick the INSERT lane refused passes the site
  on), `test_candidate_routes.py` and `test_image_flow.py` (an old `depicts` no page serves needs no
  judgement, the targets left out of the pool picks, the next candidate from the refusal to the
  rewritten targets, also through the command line), `test_repicture.py` (what a need gave up on),
  `test_image_roles_cli.py` (`pool-picks` and its two files), `test_d59_thumbnails.py` (the picks
  refused for the file, the run that claims the next pick, no NULL while a `depicts` is untried, the
  D17 outcomes and owner list) and `test_owner_list_final.py` (the run lists, the last hero plan, the
  research reason `--final` asks for). The review's rules: `test_d59_thumbnails.py` (the fetch's
  wordings that refuse the file, read out of the code that records them, and the ones that do not;
  a fetch that got no answer; the runs that claim one file; a site refused twice for its state; a
  dropped pick emptied on the INSERT refusal alone, with every refusal in the evidence; the owner
  list's reason after the targets were written again), `test_image_flow.py` (a pick a later run
  wrote stays the target) and `test_owner_list_final.py` (a hero row a later lane answered).
  `image_roles/mutation_sweep.py "img a5"`: 46 cases, and `mechanical/mutation_sweep.py
  "d25-owner: a5"`: 12 cases (the numbers of the last run are in the commit that added them).

---

## 5. Measurements (read-only, 2026-09-26)

**How:** `served_image/run.py read` and `precheck` against WD1's harvest
(`.claude/worktrees/wd1/output/remediation/fields/harvest`, 5,004 sites, 4,633 with an item, 4,536
entities), run directories and a throwaway sample builder outside the repository
(`C:/tmp/wd2_measure/`). The sample: the 60 sites of `draw-2026-09-25b` plus the 140 other curated
sites with the smallest md5(site id), 198 of them shown.

| population | sites | serve an image | CONFIRMED by P18 | by P373 | unconfirmed | serve nothing |
|---|---|---|---|---|---|---|
| sample | 198 | 155 | 34 | 78 | 43 | 43 |
| every shown site | 4,926 | 4,084 | 794 | 2,106 | 1,184 | 842 |

So the pre-check confirms 112 of 155 served images in the sample (72 %) and 2,900 of 4,084 overall
(71 %). Against the acceptance's stage-1 verdicts on the same files: CORRECT 30 (27 CONFIRMED),
WRONG 10 (**8 CONFIRMED**), UNVERIFIABLE 1 (CONFIRMED). The served files are the ones the
acceptance asked about.

The thumbnails (every shown site): 2,246 local files, 1,416 Commons originals, 262 Commons `/thumb/`
renderings - every one at a width Commons no longer renders - and 24 on other hosts. Of the 157
sites whose thumbnail is all they serve: 133 Commons originals, 14 other hosts, 10 broken
renderings, no local file.

`export-check` of the sample (a throwaway handoff, no answers, no writes): 154 questions in 13
batches, 1 thumbnail recorded unfetchable (a deleted Commons file, HTTP 404), 1 broken `400px`
thumbnail shown through its file (Ayanis Kalesi, whose file is a photograph of Toprakkale).

**The scope review's funnel** (`scope_review.py export` and `export-round --round 0` into a
throwaway directory, WD1's harvest): 5,004 curated rows exported, **526 questions in 44 batches** -
signals `no-item` 362, `wikidata` 131 (mountain 74, island 23, cape 7, valley 6, rock formation 5,
forest 5, lake 4, peninsula 3, river 3, canyon 1, volcano 1, anomaly 1), `type` 56, `pending` 14
(a site can carry several). The Baltic Sea Anomaly, the three Bosnian "pyramids" and the Yonaguni
Monument are among them. Many `mountain` items are hillforts whose item is the hill - the agent
decides each; a wrong item is L5's to fix first.
