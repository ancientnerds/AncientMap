export const meta = {
  name: 'brief-fleet',
  description: 'One fresh Opus 5.6 agent per batch of a repair lane: it prints its brief, does exactly what it says and records its answers',
  phases: [{ title: 'Answer', detail: 'one agent per batch' }, { title: 'Retry', detail: 'batches without all answers, once more' }],
}
// args: {name, brief: "command with {batch}", batches: [..], effort, width, note, economy: false, group: 1}
// numbered packets instead of batches: {packets: "second-a-packets/p", from: 1, to: 135} -> .../p001 to .../p135
// group n: one agent takes n batches ("b1 b2"), the brief then loops over them: for b in {batch}; do ... $b; done
// economy (the owner's order of 2026-12-22: at most half of a weekly limit) is on unless it is switched off
const ECONOMY = `ECONOMY - the owner's order of today. It overrides what the brief says about reading whole articles, about looking for further sources and about "no cap" on requests. Per batch use about 25 tool calls and about 100,000 characters of page text in total.
1. Print all prompts of the batch in one command.
2. Decide per question which one or two pages most likely settle it, and read those of ALL questions in ONE call: \`./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'\`, one line per page (\`--url '<url>' --find '<exact words>' '<other words>' --max 1200\`), then \`E\`. A second and, where it is needed, a third such call for what is still open. Never print a whole page or article, never the same page twice. Of the cached Wikipedia article print only the passages about the question (about 1,500 characters).
3. Stop at the first register, excavation, museum, university or scholarly page that states the point, or at two other pages that agree. No further confirmation. A contradiction you meet while reading is recorded as the rules say; do not go looking for one.
4. At most one WebSearch per question, only when these pages do not settle it. A refused search is not replaced by another search tool or a catalogue's search (OpenAlex, Crossref, DOAJ, archive.org, Wikipedia's search page). A throttled page is not waited for: take another one.
5. Write all answer files in one command, check them all in one, record them all in one. An answer the check refuses is corrected before it is recorded. Keep reasoning texts short.
6. "Not found" is an answer only when you read at least the site's article or item and one page outside it; what only a refused search could decide stays unrecorded and is named in problem. An empty or hedged true answer is better than a guess.
Never start Python without a script on its standard input. Helper files only in your batch's scratch directory, never under a shared name in /tmp; checked drafts of an earlier agent there may be used.`
const RESULT = { type: 'object', required: ['recorded', 'of', 'problem'], properties: {
  recorded: { type: 'integer', description: 'answers recorded for this batch in total, also those that were there before' }, of: { type: 'integer', description: 'questions of the batch' },
  problem: { type: 'string', maxLength: 500, description: 'empty, or what stopped you or needs the orchestrator' } } }
const prompt = b => `You are one answering agent of the Ancient Nerds site repair (the owner's own project, Claude Code session, working directory C:/PythonProjects/AncientMap, Git Bash). Get your brief by running this in the foreground:

cd /c/PythonProjects/AncientMap && ${args.brief.replaceAll('{batch}', b)} 2>/dev/null

It is your complete job: follow it exactly. Use the paths as given and run every command from C:/PythonProjects/AncientMap. Produce the answer files it names and record them with the command it names; answers that are recorded already stay as they are, do only the open ones. Write nothing else, no git, no subagents, no other repository files.
Take each question on its own and with full care: these facts and texts go live on a public site. Never invent a source, a quote or a number; what no page says is reported as not found. When a page is throttled (403 or 429) never treat it as a finding.
Your model is claude-opus-5-6; if your system prompt names another one, stop and say so without recording.${args.economy === false ? '' : '\n' + ECONOMY}${args.note ? '\n' + args.note : ''}`
const ask = (b, phase) => agent(prompt(b), { label: `${args.name}:${b}`, phase, schema: RESULT, effort: args.effort || 'medium' }).then(r => ({ b, r }), e => ({ b, r: null, e: String(e).slice(0, 200) }))
async function pool(items, width, fn) {
  let next = 0; const out = []
  await parallel(Array.from({ length: Math.min(width, items.length) }, () => async () => { while (next < items.length) { const i = next++; out[i] = await fn(items[i]); if ((i + 1) % 10 === 0) log(`${args.name}: ${i + 1} of ${items.length}`) } }))
  return out
}
const batches = args.batches || Array.from({ length: args.to - args.from + 1 }, (_, i) => args.packets + String(args.from + i).padStart(3, '0'))
const size = args.group || 1
const work = Array.from({ length: Math.ceil(batches.length / size) }, (_, i) => batches.slice(i * size, (i + 1) * size).join(' '))
const short = x => !x || !x.r || x.r.recorded < x.r.of
const first = await pool(work, args.width || 14, b => ask(b, 'Answer'))
const failed = first.filter(short).map(x => x && x.b).filter(Boolean)
const again = failed.length ? await pool(failed, args.width || 14, b => ask(b, 'Retry')) : []
const all = [...first, ...again].filter(Boolean)
return { name: args.name, batches: batches.length, agents: work.length, open: failed.filter(b => !again.some(x => x && x.b === b && !short(x))), problems: all.filter(x => x.r && x.r.problem).map(x => `${x.b}: ${x.r.problem}`).slice(0, 60) }
