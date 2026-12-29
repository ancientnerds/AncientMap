import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import { expect, it, vi } from 'vitest'

it('reports a failed flag download to the caller even when the country list loaded', async () => {
  const script = readFileSync(new URL('../downloadFlags.cjs', import.meta.url), 'utf8')
  const process = { exitCode: 0 }
  const errors = vi.fn()
  const modules = {
    path,
    fs: {
      existsSync: name => !name.endsWith('.webp'),
      createWriteStream: () => ({ close: vi.fn() }),
      unlinkSync: vi.fn(), readdirSync: () => [],
    },
    https: {
      get(url, receive) {
        receive(url.endsWith('.json')
          ? { statusCode: 200, on: (event, cb) => cb(event === 'data' ? '{"de":"Germany"}' : undefined) }
          : { statusCode: 404 })
        return { on: vi.fn() }
      },
    },
  }
  await runInNewContext(script, {
    process, __dirname: 'scripts', require: key => modules[key], console: { log: vi.fn(), error: errors },
  })
  expect(errors).toHaveBeenCalledWith(expect.stringMatching(/Failed to download de: .*404/))
  expect(process.exitCode).toBe(1)
})
