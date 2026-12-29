import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import { expect, it, vi } from 'vitest'

const source = readFileSync(new URL('../generate_great_circle_geojson.cjs', import.meta.url), 'utf8')
function generate(fs) {
  const modules = { fs, path }
  runInNewContext(source, { __dirname: 'scripts', require: key => modules[key], console: { log: vi.fn() } })
}

it('reports when there are no input layers to interpolate', () => {
  expect(() => generate({ existsSync: () => false })).toThrow(/no input layers/i)
})

it('keeps 50 intervals per segment if just one layer is present', () => {
  const writeFileSync = vi.fn()
  generate({
    existsSync: key => key.endsWith('ley_lines.geojson'),
    readFileSync: () => JSON.stringify({
      features: [{ properties: { name: 'route' }, geometry: { type: 'LineString', coordinates: [[0, 0], [1, 1]] } }],
    }),
    writeFileSync,
  })
  expect(writeFileSync).toHaveBeenCalledOnce()
  expect(JSON.parse(writeFileSync.mock.calls[0][1]).features[0].geometry.coordinates).toHaveLength(51)
})
