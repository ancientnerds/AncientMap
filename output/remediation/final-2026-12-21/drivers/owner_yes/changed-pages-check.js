export const meta = {
  name: 'changed-pages-check',
  description: 'Fresh readers hold every changed page against itself and its sources; a second reader tries to refute each finding',
  phases: [{ title: 'Read' }, { title: 'Refute' }, { title: 'Hints' }],
}
const DIR = 'C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/owner-yes'
const RULES = `Rules that are settled, do not report them as errors:
- "start" is the first year of the site, negative = BC. A period word stands for the FIRST year of its period band (Neolithic -> the band's edge), a century for its first year ("3rd century BC" = -300, "1st century AD" = 1). "period" is the bucket the start falls into. Bands: < 4500 BC, 4500 - 3000 BC, 3000 - 1500 BC, 1500 - 500 BC, 500 BC - 1 AD, 1 - 500 AD, 500 - 1000 AD, 1000 - 1500 AD. "< 4500 BC" is stored as -4501 when only "before 4500 BC" is known. No start = "Undated", which is right when no page gives a date.
- Country names the owner uses: England, Scotland, Wales, Türkiye, USA; "Palestine" for the West Bank, "Syria (Golan Heights)", "Kosovo".
- The point may be a few hundred metres off without being an error (up to about 1 km for a large site, 300 m for a single monument).
- "scope": null means shown. Card texts are short teasers and may leave things out; they must not say anything wrong.
- Never use ancientnerds.com as a source. No request to any outside service may carry a person's name, a mail address or this project's name. A page that refuses the program (403, captcha) is left alone.`
const FIND = { type: 'object', required: ['read', 'findings'], properties: {
  read: { type: 'array', items: { type: 'string' }, description: 'first 8 characters of every site_id you read' },
  findings: { type: 'array', items: { type: 'object', required: ['site_id', 'field', 'grade', 'problem', 'quote', 'url', 'fix'], properties: {
    site_id: { type: 'string' }, field: { type: 'string', enum: ['name', 'country', 'point', 'type', 'start', 'source_url', 'links', 'picture', 'description', 'card'] },
    grade: { type: 'string', enum: ['error', 'unclear'] }, problem: { type: 'string' }, quote: { type: 'string', description: 'verbatim words from the source that prove it, or from the page for a contradiction inside the page' },
    url: { type: 'string' }, fix: { type: 'string', description: 'the exact corrected value or the corrected sentence' } } } } } }
const VERDICT = { type: 'object', required: ['verdicts'], properties: { verdicts: { type: 'array', items: { type: 'object', required: ['site_id', 'field', 'stands', 'why', 'fix', 'quote', 'url'], properties: {
  site_id: { type: 'string' }, field: { type: 'string' }, stands: { type: 'boolean' }, why: { type: 'string' }, fix: { type: 'string' }, quote: { type: 'string' }, url: { type: 'string' } } } } } }
const HINT = { type: 'object', required: ['answers'], properties: { answers: { type: 'array', items: { type: 'object', required: ['site_id', 'verdict', 'set', 'why', 'quote', 'url'], properties: {
  site_id: { type: 'string' }, verdict: { type: 'string', enum: ['write', 'write_better', 'do_not_write'] },
  set: { type: 'object', properties: { name: { type: 'string' }, period_start: { type: ['integer', 'null'] }, wikidata_qid: { type: 'string' }, enwiki_title: { type: 'string' } } },
  why: { type: 'string' }, quote: { type: 'string' }, url: { type: 'string' } } } } } }
const read = n => `You check pages of a public site about ancient places, after values on them were corrected today. Read the file ${DIR}/PAGES/page-${n}.json (up to 9 pages). Each entry has "page" (what the visitor sees now), "changed" (what was corrected today: was -> is) and "evidence_used".

For EVERY page do both:
1. Hold the page against itself: do name, country, point, type, start, description and card text agree with each other after the change? A text that still tells the old country, the old name, the old date or another place is an error. Names in "names" are only for the search.
2. Hold every CHANGED value against at least one source outside the page (open it with WebFetch or curl): does the source place, date or name THIS site so? For a point, compute the distance between the page's point and the point the source prints or the place OpenStreetMap / Wikidata / a heritage register shows, and look whether the point falls into a wrong village, sea or country.
Report only what you can prove with words you have read (verbatim quote and url). "error" = the visitor reads something wrong; "unclear" = a reasonable doubt you cannot settle. No finding is a good result; do not invent any. Write no files in the repository; scratch files go to C:/tmp/pages-${n}/.
${RULES}`
const refute = (n, f) => `A reader reported these findings on pages of a public site about ancient places. Try to REFUTE each one: open the quoted source yourself, look for a better one, and check the page in ${DIR}/PAGES/page-${n}.json. A finding stands only when the page is really wrong for the visitor and the fix is right. If the problem is real but the fix is not, stands = true with your better fix. Return one verdict per finding, with a verbatim quote and url. Write no files in the repository.
${RULES}
Findings:
${JSON.stringify(f, null, 1)}`
const hints = `Readers of a public site about ancient places left hints. You are the second reader: decide for each whether the proposal is to be written. Read ${DIR}/HINTS.json. For a Wikidata proposal open the item (https://www.wikidata.org/wiki/Special:EntityData/<QID>.json) and the item that is linked now: which of the two IS the place our page shows (its name, point, period and text, which you can read at https://ancientnerds.com/... through the live row given; do not cite that site as a source)? A link is better only when the item means exactly this site; when our current item carries the English article our page rests on, keep it unless it is plainly another place. When you propose a new wikidata_qid and it has an English article, give enwiki_title too. For names: the usual English name in the literature or at the institution that runs the site; two pages with the same name should be told apart by the place name. For a start: the first year of the site, negative = BC (a building of 9 BC = -9; a century word = its first year).
"set" holds only the fields to be written (name, period_start, wikidata_qid, enwiki_title); empty for do_not_write. Give a verbatim quote and url for each. Write no files in the repository.
${RULES}`
const packets = args.packets
const [pages, hint] = await Promise.all([
  pipeline(packets,
    n => agent(read(n), { label: `read:${n}`, phase: 'Read', schema: FIND }),
    (r, n) => !r ? { n, dead: true } : r.findings.length === 0 ? { n, read: r.read, findings: [], verdicts: [] }
      : agent(refute(n, r.findings), { label: `refute:${n}`, phase: 'Refute', schema: VERDICT }).then(v => ({ n, read: r.read, findings: r.findings, verdicts: v ? v.verdicts : null }))),
  args.hints ? agent(hints, { label: 'hints', phase: 'Hints', schema: HINT }) : Promise.resolve(null),
])
return { pages, hints: hint }