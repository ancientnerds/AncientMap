# Film knowledge

Every Ancient Nerds film rests on a ledger: each row one checked statement with its source, its address and the words of the source.
Once the owner has approved a film's text, its facts enter our database by themselves (his decision, 31 December 2026). Lyra and Theo use
them and name the **original source**, never our film. Where a site page says something else, a proposal comes up. A page changes only with his yes.

| Part | Where |
|---|---|
| Rules of a delivery | `pipeline/lyra/film_knowledge_rules.py` |
| Tables and storing | `pipeline/lyra/film_knowledge.py`, migration `0037_film_knowledge.sql` |
| Address for the studio | `api/routes/studio_knowledge.py` |
| Search index | `api/services/film_fact_index.py`, nightly with `scripts/build_lyra_index.py` |
| Readers | `vector_search(collection="film_facts")` and Lyra's own retrieval, Theo's adapter `film_facts` |
| Design | [2026-12-31-film-knowledge-design.md](../superpowers/specs/2026-12-31-film-knowledge-design.md) |

This page is the contract with the film studio. The studio needs nothing else from us.

## 1. Write `knowledge.json`

A ledger is a working paper. It says "He lost it there", "for the walk in 08a", "So the film never says that he drowned". A reader who finds one row alone, a year
later, understands none of it. So Claude writes, for one film, from its ledger, its script and the present text of its site page:

```json
{
  "facts":      [{"id": "c1", "statement": "…", "contested": false}],
  "left_out":   [{"id": "x9", "reason": "…"}],
  "page_notes": [{"kind": "contradicts", "field": "description", "page_says": "…", "fact_ids": ["c1"], "note": "…", "proposal": "…"}]
}
```

Every row whose status begins with `confirmed` (also `confirmed on the scan`) stands in exactly one of the first two lists. Rows with another status stand in neither.

### Before that: the ledger's `source` and `url`

A reader sees `source` as the name of the source. So it holds the author, the title, the year and the page, and nothing else. "Read by us at this address", "the
checking program gets no text here" and other remarks about our work belong into `claim` or into no field at all. A calculation of ours has no source: its row goes to `left_out`.
`url` holds the addresses of that source, separated by spaces, and a space inside an address is written `%20`. The first address that is not Wikipedia is the one a reader gets.

### A statement

1. **It stands alone.** It names the place, the person and the time that it is about. No "he", "the city", "the same letter" without the name in the same statement. The reader has never seen the film, the ledger or the row above. Take a missing name from the other rows of the ledger or its sources, never from memory.
2. **It says what the row says and nothing more.** No new number, no new name, no conclusion, no stronger word. "Doe writes that…" stays a report and does not become a fact. A guess of a scholar stays that scholar's guess.
3. **It is about the past or about its sources, not about our work.** Everything that guides the film goes: what it may say, shows, leaves out, how a picture is drawn, our count of a passage. If the row is a fact and a remark for the film, write the fact. The words "the film", "this film", "our short", "our script" and "voice-over" are refused.
4. **It names who says it** wherever that matters: an eyewitness, an ancient author, a later scholar, a legend. A legend is told as a legend.
5. **It is plain English**, one to three sentences, 20 to 600 letters, no capitals for emphasis, no row numbers, no quotation in another language (the row keeps the original words). A short quotation of an English source is welcome where the wording matters.
6. **A number in digits stands in the row** as the same number. Write out the others as the row does. Do not convert units, eras or currencies.

`contested` is true when the row or another row of the ledger shows that good sources disagree about this very statement, or that it speaks against the usual telling. The statement then names both sides or says that others disagree, as far as the row does.

### Leave out

Only a row that is no knowledge about the past or its sources: a remark on how to film, on a picture's size, on rights, a search that found nothing (unless the silence is itself a finding that the row states, such as "no paper of the time mentions him"), a second copy of a statement that another row makes just as well (name that row in the reason). Leave out nothing because it is small.

### A page note

Compare the site page's present fields with the facts. A note is worth it only where the page would be **wrong** beside a fact (`contradicts`) or where it lacks what a visitor of that place would clearly expect to read (`missing`, at most two for a film). No note about style, none about a story that is merely nice. The start of a site follows our own period rules, so a start needs a note only when it is wrong by a whole period. `page_says` is the passage word for word as the page has it today, or empty for `missing`. `field` is one of `description`, `card`, `start`, `type`, `point`, `name`. `proposal` is the sentence that could stand there, carried by the named facts alone.

### Then a second reader

Another Claude, who did not write it, reads every statement beside its row and answers for each: does it say more than the row, less than it should, something else? Does it stand alone? Repair what fails and read those again. A statement that still fails is left out with that reason.

## 2. Send it

`POST https://ancientnerds.com/api/studio/knowledge`, header `X-Internal-Key` with the value of `STUDIO_KNOWLEDGE_KEY`, JSON of at most 1 MB (1,048,576 bytes, nginx takes no more).
`?dry_run=true` answers the same and writes nothing.

```json
{
  "film": "sample-hill-lamp",
  "studio_film": "an20270103-an-sample-hill-lamp",
  "order": {"…": "order.json as it is, with words.text"},
  "script": "script.txt as it is",
  "ledger_csv": "ledger.csv as it is",
  "site_page": "https://ancientnerds.com/sites/<country>/<name>-<id8>",
  "video": null,
  "knowledge": {"facts": [], "left_out": [], "page_notes": []}
}
```

| Field | Meaning |
|---|---|
| `film` | the slug of the order, small letters, digits and single hyphens, at most 80. The key of everything |
| `studio_film` | the film's folder in the studio, at most 120 letters, or null while it is not ordered. Null keeps the one we have |
| `order` | `order.json`. We read `project` (must be `an`), `format`, `slug` (the same as `film`), `title`, `language`, `script_sha256` and `words.text {words, date}`, the owner's yes to the text. Other fields are ignored |
| `script`, `ledger_csv` | the files, read as bytes and decoded as UTF-8, nothing changed. The SHA-256 of `script` has to be `order.script_sha256` |
| `site_page` | the address of the film's site page, as the page itself has it |
| `video` | null, or `{"youtube_id": "eleven letters", "public_at": "2027-01-05T16:00:00+01:00"}`, the time with its zone |
| `knowledge` | `knowledge.json` of section 1 |

**A delivery is the film's complete present state, and the last one wins.** Build it from the files at the moment of sending. Never keep a body and send it again later: an old body brings the old state back.
The same state twice changes nothing (`changed: false`), so a studio may send whenever it is unsure. Rows that are gone, left out or refused now are withdrawn with that reason, never deleted.

**When to send:** once the owner has approved the text and `knowledge.json` is written and read a second time, again after each change of these files, and again when the film has its address on YouTube.
`video: null` says nothing about a film that is public already: its link stays. It clears a date that still lies ahead.

**The owner takes his yes back:** `{"film": "sample-hill-lamp", "withdrawn": "his words"}` is enough, nothing else is read. Every fact of the film goes and no proposal stays open.
An ordinary delivery afterwards brings all of it back, so send none until he has given a new yes. The withdrawal also forgets the video: if the film is still online when the new yes comes, that delivery has to name it again. A film that is only not made keeps its facts: it is not withdrawn.

### The answer: 200

```json
{
  "film": "sample-hill-lamp",
  "changed": true,
  "dry_run": false,
  "site": {"id": "uuid", "name": "Sample Hill", "url": "https://ancientnerds.com/sites/…"},
  "facts": {"received": 90, "stands": 84, "new": 84, "updated": 0, "withdrawn": 0, "refused": 2, "left_out": 4},
  "refused": [{"id": "x2", "reason": "status is 'not confirmed', not confirmed"}],
  "sources": 41,
  "notes": {"open": 1, "new": 1, "refused": [{"field": "card", "note": "…", "reason": "the page does not say these words (page_says)"}]},
  "receipt": 17
}
```

`received` is the number of ledger rows, and `stands` + `refused` + `left_out` make it up. `new`, `updated` and `withdrawn` say what this delivery changed. `sources` counts the different addresses.
After a withdrawal `site` is null and `stands` is 0, and the other row counts are those of the last delivery, so the sum does not hold there. `receipt` is null when nothing changed and in a dry run. **Show every refused row and note with its reason.** Refused rows with a status other than `confirmed` are normal. Any other reason is a fault in the ledger or in `knowledge.json`: mend the file and send again.

### Everything else

| Code | Body | Meaning | Send again? |
|---|---|---|---|
| 422 | `{"problems": ["…"]}` | No approved film of ours, or the files do not fit together. Nothing was written. Faults of form come first, then those of the content all at once, then a site page we do not have | after mending |
| 422 | `{"detail": […]}` | A wrong query parameter, such as `dry_run=maybe` | after mending |
| 413 | JSON `detail`, or a page of nginx | More than 1 MB | no |
| 403 | `{"detail": "…"}` | The key is wrong or missing | no |
| 503 | JSON `{"detail": "STUDIO_KNOWLEDGE_KEY not configured"}` | We have no key set | no |
| 503 | **plain text**, header `Retry-After: 120` | Our server is restarting | yes, after that time |
| 500, or no answer | anything | Our fault or the network's. Whether it was written is unknown | yes, it does no harm |

### Read the state

`GET https://ancientnerds.com/api/studio/knowledge`, the same key. The dashboard shows this and computes nothing itself.

```json
{
  "at": "2026-12-31T12:00:00+00:00",
  "totals": {"films": 11, "public": 0, "facts": 930, "contested": 60, "sources": 400, "refused": 18, "notes_open": 13, "indexed": 930},
  "films": [{
    "film": "sample-hill-lamp", "studio_film": null, "title": "An Invented Film",
    "site": {"name": "Sample Hill", "url": "https://ancientnerds.com/sites/…"},
    "state": "approved", "withdrawn_reason": null, "text_approved_on": "2026-12-31",
    "youtube_id": null, "public_at": null,
    "facts": 84, "contested": 6, "withdrawn": 0, "left_out": 4, "sources": 41, "indexed": 84,
    "refused": [{"id": "x2", "reason": "…"}],
    "notes": [{"id": 12, "kind": "contradicts", "field": "description", "page_says": "…", "fact_ids": ["c1"], "note": "…", "proposal": "…", "state": "open", "decision_words": null}],
    "refused_notes": [{"field": "card", "note": "…", "reason": "…"}],
    "received_at": "…", "changed_at": "…"
  }]
}
```

- `state`: `approved` (the text has the owner's yes, the film is not public), `public` (it has an address and its hour has come) or `withdrawn`.
- `facts` are the ones that stand. `indexed` is how many of them Lyra and Theo find at this moment. It follows a delivery by up to a minute. A lower number an hour later is a fault worth showing, and null means that the search index does not answer.
- `notes` are the proposals for the site page: `open`, `accepted` (the owner said yes, the page is not written yet), `written` or `declined`. The studio only shows them. They are decided in an Ancient Nerds session.
- `site` is null when the site has no page any more. `received_at` is the first delivery, `changed_at` the last one that changed something. The film that changed last stands first.

`GET https://ancientnerds.com/api/studio/knowledge/page?site_page=<address, percent-encoded>` answers the present fields of a site page, which the notes are compared with:
`{"id", "name", "country", "type", "period", "start", "end", "lat", "lon", "description", "card"}`. A field without a value is null. 404 when the address is no page of ours.

### The first time on a server

Create the search collection once after the deployment and before the first delivery, so that no question falls between: `docker compose exec api python scripts/build_lyra_index.py --collection film_facts`.

## 3. Decide the page notes

In an Ancient Nerds session, with the owner's words. Nothing on a page changes by a decision here, the text goes through the write lanes of the site remediation.

```
docker compose exec api python -m pipeline.lyra.film_knowledge notes [--all]
docker compose exec api python -m pipeline.lyra.film_knowledge decide 12 accepted --words "the owner's words"
docker compose exec api python -m pipeline.lyra.film_knowledge decide 12 written --words "journal entry …"
```
