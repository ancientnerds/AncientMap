export const meta = {
  name: 'brief-fleet',
  description: 'One fresh Opus 5.6 agent per batch of a repair lane: it prints its brief, does exactly what it says and records its answers',
  phases: [{ title: 'Answer', detail: 'one agent per batch' }, { title: 'Retry', detail: 'batches without all answers, once more' }],
}
// args: {name, brief: "command with {batch}", batches: [..], effort, width, note}
const RESULT = { type: 'object', required: ['recorded', 'of', 'problem'], properties: {
  recorded: { type: 'integer', description: 'answers recorded for this batch in total, also those that were there before' }, of: { type: 'integer', description: 'questions of the batch' },
  problem: { type: 'string', maxLength: 500, description: 'empty, or what stopped you or needs the orchestrator' } } }
const prompt = b => `You are one answering agent of the Ancient Nerds site repair (the owner's own project, Claude Code session, working directory C:/PythonProjects/AncientMap, Git Bash). Get your brief by running this in the foreground:

cd /c/PythonProjects/AncientMap && ${args.brief.replaceAll('{batch}', b)} 2>/dev/null

It is your complete job: follow it exactly. Use the paths as given and run every command from C:/PythonProjects/AncientMap. Produce the answer files it names and record them with the command it names; answers that are recorded already stay as they are, do only the open ones. Write nothing else, no git, no subagents, no other repository files.
Take each question on its own and with full care: these facts and texts go live on a public site. Never invent a source, a quote or a number; what no page says is reported as not found. When a page is throttled (403 or 429) wait and try again, and never treat it as a finding.
Your model is claude-opus-5-6; if your system prompt names another one, stop and say so without recording.${args.note ? '\n' + args.note : ''}`
const ask = (b, phase) => agent(prompt(b), { label: `${args.name}:${b}`, phase, schema: RESULT, effort: args.effort || 'high' }).then(r => ({ b, r }), e => ({ b, r: null, e: String(e).slice(0, 200) }))
async function pool(items, width, fn) {
  let next = 0; const out = []
  await parallel(Array.from({ length: Math.min(width, items.length) }, () => async () => { while (next < items.length) { const i = next++; out[i] = await fn(items[i]); if ((i + 1) % 10 === 0) log(`${args.name}: ${i + 1} of ${items.length}`) } }))
  return out
}
const short = x => !x || !x.r || x.r.recorded < x.r.of
const first = await pool(args.batches, args.width || 14, b => ask(b, 'Answer'))
const failed = first.filter(short).map(x => x && x.b).filter(Boolean)
const again = failed.length ? await pool(failed, args.width || 14, b => ask(b, 'Retry')) : []
const all = [...first, ...again].filter(Boolean)
return { name: args.name, batches: args.batches.length, open: failed.filter(b => !again.some(x => x && x.b === b && !short(x))), problems: all.filter(x => x.r && x.r.problem).map(x => `${x.b}: ${x.r.problem}`).slice(0, 60) }
