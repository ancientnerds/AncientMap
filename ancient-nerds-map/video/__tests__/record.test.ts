import { afterEach, expect, it, vi } from 'vitest'

// Run the recorder entry point against a failed animation, a failed encode and
// a successful site in the same session, with no Chrome, Vite or filesystem.
const calls = vi.hoisted(() => ({
  targets: ['animation', 'encode', 'amd', 'success', 'missing'].map(name => ({
    input: name === 'missing' ? '' : `sites/${name}.json`, out: name, completed: `markers/${name}`,
  })),
  close: vi.fn(),
  encode: vi.fn(),
  write: vi.fn(),
  unlink: vi.fn(),
}))
vi.mock('child_process', () => ({
  spawn: () => ({ stdout: { on: (_: string, ready: (data: string) => void) => ready('Local:') }, on: vi.fn() }),
}))
vi.mock('fs', () => ({
  mkdirSync: vi.fn(), unlinkSync: calls.unlink, writeFileSync: calls.write,
  readFileSync: (file: string) => JSON.stringify(file === 'empty.json' ? [] : calls.targets),
}))
vi.mock('puppeteer', () => ({
  default: { launch: async () => ({
    close: calls.close,
    newPage: async () => ({
      on: vi.fn(), goto: vi.fn(), exposeFunction: vi.fn(),
      evaluate: async (code: string) => {
        if (code === 'sites/animation.json') throw new Error('camera failed')
        if (code.includes('WEBGL_debug_renderer_info')) {
          return process.env.SITE_SHORT_INPUT === 'sites/amd.json' ? 'ANGLE (AMD Radeon)' : 'ANGLE (NVIDIA)'
        }
        return 'READY'
      },
    }),
  }) },
}))
vi.mock('../scenes/site-short', () => ({
  siteShortScenes: ['opening', 'return'].map(name => ({
    name, duration: 1,
    run: async ({ fire }: { fire: (code: string) => void }) => fire(String(process.env.SITE_SHORT_INPUT)),
  })),
}))
vi.mock('../utils/capture', () => ({
  bindRecorderFunctions: vi.fn(), injectTimeControl: vi.fn(),
  StreamRecorder: class { async stop() {} },
}))
vi.mock('../utils/encode', () => ({ encodeScene: calls.encode }))

afterEach(() => {
  vi.resetModules()
  vi.resetAllMocks()
})

async function record(...args: string[]) {
  const { argv, exitCode } = process
  const env = [process.env.SITE_SHORT_INPUT, process.env.STUDIO_SCENE_INPUT]
  const signals = ['SIGTERM', 'SIGINT'] as const
  const existing = new Set(signals.flatMap(signal => process.listeners(signal)))
  const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
  const warnings = vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.spyOn(console, 'log').mockImplementation(() => {})
  const exit = vi.spyOn(process, 'exit').mockImplementation(() => undefined as never)
  calls.encode.mockImplementation((name, _, out) => {
    if (name === 'return' && out === 'encode') throw new Error('encoder failed')
    return { mp4: 'clip.mp4', fast: 'preview.mp4' }
  })
  try {
    process.argv = ['node', 'record.ts', 'opening,return', ...args]
    await import('../record')
    await vi.waitFor(() => expect(calls.close.mock.calls.length + exit.mock.calls.length).toBeGreaterThan(0))
    return {
      status: exit.mock.calls[0]?.[0] ?? process.exitCode,
      errors: errors.mock.calls.flat().map(String).join('\n'),
      warnings: warnings.mock.calls.flat().map(String).join('\n'),
    }
  } finally {
    process.argv = argv
    process.exitCode = exitCode
    for (const [i, key] of ['SITE_SHORT_INPUT', 'STUDIO_SCENE_INPUT'].entries()) {
      if (env[i] === undefined) delete process.env[key]
      else process.env[key] = env[i]
    }
    for (const signal of signals) {
      for (const fn of process.listeners(signal)) if (!existing.has(fn)) process.off(signal, fn)
    }
    vi.restoreAllMocks()
  }
}

it('reports failed commands and only confirms sites after every scene encoded', async () => {
  calls.unlink.mockImplementationOnce(() => { throw new Error('WebM locked') })
  const { status, errors, warnings } = await record('--batch', 'targets.json')
  expect(status).toBe(1)
  expect(warnings).toContain('WebM locked')
  expect(errors).toContain('camera failed')
  expect(errors).toContain('encoder failed')
  expect(errors).toContain('AMD Radeon')
  expect(errors).toContain('missing input')
  expect(calls.encode.mock.calls.map(([, , out]) => out)).toEqual(['encode', 'encode', 'success', 'success'])
  expect(calls.write).toHaveBeenCalledExactlyOnceWith('markers/success', 'sites/success.json', { flag: 'wx' })
  expect(calls.write.mock.invocationCallOrder[0]).toBeGreaterThan(calls.encode.mock.invocationCallOrder.at(-1)!)
})

it.each([
  [['--batch'], '--batch needs a value'],
  [['--batch', 'empty.json'], '--batch must contain at least one recording target'],
  [['--input', '--portrait'], '--input needs a value'],
  [['--out', '  '], '--out needs a value'],
  [['--fps', '0'], '--fps must be positive'],
  [['--fps', 'Infinity'], '--fps must be positive'],
])('refuses %j before launching a recording', async (args, reason) => {
  const { status, errors } = await record(...args)
  expect(errors).toContain(reason)
  expect(status).toBe(1)
  expect(calls.close).not.toHaveBeenCalled()
  expect(calls.encode).not.toHaveBeenCalled()
})
