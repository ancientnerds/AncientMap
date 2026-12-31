# Film knowledge: the checked facts of our films flow into the database

Owner's order, 31 December 2026: the knowledge that the making of our films produces has to be integrated into the Ancient Nerds
knowledge base cleanly and automatically, from the film studio on the Mac, and the studio's dashboard has to show all of it.

His decisions of the same day:

| Question | Decision |
|---|---|
| Use | Lyra and Theo use the facts by themselves and name the **original source**. Where a site page does not fit a fact, a **proposal** comes up. A page changes only with his yes. |
| Scope | Only films of Ancient Nerds. Nothing from another channel of the studio. |
| When | As soon as he has approved the film's text. The link to the film follows when it is public. |
| Go-live | Yes, once every check is green. |

## The parts

```
studio (Mac)  --POST the film's order-->  api: /api/studio/knowledge  -->  film_knowledge, film_facts, film_page_notes, film_knowledge_receipts
dashboard     <--GET the state---------   api: /api/studio/knowledge
                                          nightly reindex and each delivery --> Qdrant "film_facts" --> Lyra (vector_search), Theo (adapter)
```

A film's ledger is a working paper: "So the film never says that he drowned", "for the walk in 08a", "He lost it there". Of 963 rows of eleven ledgers 155 name
another row by its number and most need the row above to be understood. Such a row is evidence, not knowledge. So the delivery holds two things: the ledger as it is, and `knowledge.json`,
in which Claude has written for every usable row **one statement that stands alone**, or why the row is no knowledge. A second reader has checked each statement against its row.
[FILM_KNOWLEDGE.md](../../procedures/FILM_KNOWLEDGE.md) says how. **Every rule that a machine can check stands once, in our code**, and the statement never replaces its evidence: the row stays beside it.

## The delivery

[FILM_KNOWLEDGE.md](../../procedures/FILM_KNOWLEDGE.md) is the contract: the fields, the answers and the errors stand there and only there. What follows is why it is so.

**The whole delivery is refused (422, all reasons of its content at once)** when: `order.project` is not `an`; `order.slug` is not `film`; `words.text` is missing;
`script_sha256` is not the SHA-256 of `script` in UTF-8; the site page names no visible curated site; the ledger lacks a column or has two rows with one id;
the script names an id the ledger does not have; the youtube id is no eleven-letter id; `knowledge` names an id twice or one the ledger does not have;
a usable row stands neither in `facts` nor in `left_out`; a note names an id that is no fact.

**A row is refused, counted and named with its reason, the rest goes in,** when it is no evidence: its status is not `confirmed…` (`not confirmed`, `candidate`, `weak`, empty),
it has no claim, no source or no web address, its source is a calculation of ours from other rows, all its addresses are Wikipedia or in `blocked_domains.txt`, or one of its addresses is ours;
or when its statement does not stand alone: shorter than 20 or longer than 600 letters, it names a row by its number, it speaks of the film, or it has a number in digits that neither the claim, the source nor `as_of` has.

**A page note is refused with its reason** when it rests on a row that did not go in, when `page_says` does not fit its kind, when the page does not say these words today (description, card and name), and when it is the third thing that the page lacks.

**What a row becomes:** `statement` from `knowledge.json`, and beside it as evidence `claim` (the row unchanged), `source`, `urls`, `as_of` and `quotes`, the passages between single quotes in the claim
(a quote opens at the start or after a space, bracket or colon and closes before a space, punctuation or the end, so that an apostrophe inside a word is none; typographic apostrophes are none).
`contested` says that the sources disagree. `proof` is `read_on_scan` for `confirmed on the scan…`, else `quote_found`. `spoken_in` are the numbers of the script's lines that name the row.

**Same delivery twice:** answered with `"changed": false`, no new receipt. What counts is what the delivery is worth under the rules of today, not its bytes: after a rule was corrected, the same delivery brings the change in.
**A new delivery of a film** updates changed rows, adds new ones and withdraws rows that are gone or now refused, with the reason. Nothing is ever deleted. A withdrawn row that comes back stands again. The address of a public film never goes back to null by itself.

**A withdrawal** needs only the film and the reason, because the order has lost the owner's word by then and the site may be gone.

## The tables (one numbered migration, models beside it)

- `film_knowledge`: one row per film. `film` primary key, `studio_film`, `title`, `format`, `language`, `site_id` (nullable, `ON DELETE SET NULL`), `script_sha256`, `content_sha256`, `text_approved_on` (date), `approval_words`, `youtube_id`, `public_at`, `withdrawn_reason`, `received_at`, `changed_at`.
  The state is never stored, one function derives it at the time of reading: `withdrawn` when a reason stands, `public` when there is a video whose `public_at` has passed, else `approved`.
- `film_facts`: primary key (`film`, `fact_id`), foreign key to `film_knowledge`. `statement`, `contested`, `proof`, `claim`, `quotes` jsonb, `source`, `urls` jsonb, `as_of`, `spoken_in` jsonb, `withdrawn_reason` (null while the fact stands), `received_at`, `changed_at`.
- `film_page_notes`: `id`, `film`, `kind`, `field`, `page_says`, `fact_ids` jsonb, `note`, `proposal`, `state` (`open`, `accepted`, `declined`, `written`, `gone`), `decision_words`, `created_at`, `decided_at`. Unique on film and `note_key`, the hash of field, `page_says` and `note`, so that a repeated delivery adds none twice and never reopens a decided one. An open note that a later delivery no longer has is `gone`.
- `film_knowledge_receipts`: every delivery that changed something: `id`, `film`, `received_at`, `content_sha256`, `counts` jsonb, `refused` jsonb, `refused_notes` jsonb.

`knowledge_claims`, `result_json` and every existing table stay untouched. The boot policy for foreign keys onto `unified_sites` needs no exception, because the key is nullable and `SET NULL`.

## Who reads it

- **Index:** Qdrant collection `film_facts`, built like the other collections (dense and BM25), one point per standing fact, deterministic ids. The index only finds: what a hit says comes from the table at that moment, as for sites and stories. A delivery indexes its film after the commit; a failure there does not fail the delivery, is logged and shows as a smaller `indexed`. The nightly reindex rebuilds the collection from the table. Withdrawn facts leave the index.
- **Lyra:** `vector_search` learns the collection `film_facts`. The answer names the original source and its address, never "our film" as the source. A contested fact is told as one. A film is named or linked only when it is public, and before that neither its title nor its slug leaves the search. Before each answer Lyra gets by herself the facts whose site is among the sites that she found for the question, and those whose rerank score says that they are about the question (measured before the release). The tool's description and the tool prompt say when to use it: a question about a place, a find or a story for which checked facts may exist.
- **Theo:** a source adapter that returns the **original work** behind a fact (its address, its title, the quotation as text), never our row as a source of its own. So a fact of a film can never count as a second witness beside its own source. A snippet is archived as the source's text and citations are checked against it, so it holds only the quoted words of the source, never our statement, and a row without a quotation is left out. One entry per address: Theo keeps the first of two entries with one address, and one book carries many facts.
- **Site pages:** nothing changes by itself. Open notes are read and decided in an Ancient Nerds session with the owner's words, and written through the existing write lanes. A small command in the API image lists them and records a decision: `python -m pipeline.lyra.film_knowledge notes [--all]`, `python -m pipeline.lyra.film_knowledge decide ID accepted|declined|written --words "…"`.

## Not built

A public list of the facts, a section on the site page, facts of other channels, automatic page changes, writes into `knowledge_claims`, copies of originals.

## Done means

- The rules above are tests: each refusal, the repeated delivery, the withdrawn and returning row, the quote reader against real ledger rows with apostrophes, the key (missing, wrong, right), the size, the dry run, no title of an unpublished film in a search result.
- One real delivery in production answers with the counts expected from the files, the second one with `changed: false`, and Lyra's search finds a fact of it with its original source.
- Every CI gate is green; a delivery touches no existing table.
