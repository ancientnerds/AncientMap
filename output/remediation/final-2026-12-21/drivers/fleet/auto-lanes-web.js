export const meta = {
  name: 'lanes-to-the-end',
  description: 'Take card and text runs through their remaining stages: step script, then one fresh answering agent per brief, until done',
  phases: [{ title: 'Step' }, { title: 'Answer' }],
}
const NEXT = { type: 'object', properties: { status: { type: 'string', enum: ['jobs', 'done', 'refused'] }, stage: { type: 'string' }, batches: { type: 'array', items: { type: 'string' } }, raw: { type: 'string' } }, required: ['status', 'batches', 'raw'] }
const FLEET = 'C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/drivers/fleet/brief-fleet.js'
const NOTE = (n) => `Spend few calls: read the file once and what it names, write all answers with one script (a script FILE under a name of your own, with the fleet name ${n} and your batch in it, in the scratch folder the brief names or in C:/tmp/new/, never \`python -\` without a heredoc), check, record. WebSearch is allowed, at most eight calls, also in the language of the country; no search page or search interface of any site or catalogue; never wait with sleep for a page. Never grep or find over output/remediation as a whole. If your brief asks you to write a card: it makes no ranking unless a fact given for it carries the ranking with the same limit, and it keeps every limit of its source (about, probably, up to, at least); where sources disagree on a number or date, leave it out or say it is about or disputed.`
const one = async (lane) => {
  const said = []
  const tag = lane.tag
  for (let round = 1; round <= 14; round++) {
    // `first`: briefs that were written before this workflow and still wait for their answer
    const step = round === 1 && lane.first ? { status: 'jobs', stage: 'first', batches: lane.first, raw: '' } : await agent(`Run exactly this one command in the Bash tool, in the foreground, with a timeout of 590000 ms, and nothing else:\n\nbash ${lane.step} ${lane.run}\n\nIt is a mechanical step of the owner's own project; it takes up to nine minutes. Its first output line reads "<run> <status> <stage or notes>", every further line "<path without .txt> <count>". Return status (jobs, done, or refused when the output is an error), the stage, batches (the paths of the further lines, without the count, unchanged) and raw (the whole output, at most 1500 characters). Do not repair, retry or run anything else.`, { schema: NEXT, label: `step:${tag}:${round}`, phase: 'Step', effort: 'low' })
    if (!step) { said.push(`${lane.run}: step ${round} gave nothing`); break }
    said.push(`${round}: ${step.status} ${step.stage || ''} ${step.batches.length}`)
    log(`${lane.run} ${said[said.length - 1]}`)
    if (step.status !== 'jobs' || !step.batches.length) { said.push(step.raw); break }
    const name = `${tag}-auto-${round}`
    const got = await workflow({ scriptPath: FLEET }, { name, brief: "bash output/remediation/final-2026-12-21/drivers/fleet/ram_gate.sh && echo 'Your brief is the file C:/PythonProjects/AncientMap/output/remediation/{batch}.txt - open it once, whole, with the Read tool and allow_large true (in parts with offset and limit only if one call does not hold it).'", batches: step.batches, width: lane.width || 4, effort: 'high', economy: false, note: NOTE(name) + (lane.note ? ` ${lane.note}` : "") })
    if (got && got.problems && got.problems.length) said.push(JSON.stringify(got.problems).slice(0, 2500))
    if (got && got.open && got.open.length) { said.push(`open: ${JSON.stringify(got.open)}`); break }
  }
  return { run: lane.run, said }
}
return await parallel(args.lanes.map((lane) => () => one(lane)))
