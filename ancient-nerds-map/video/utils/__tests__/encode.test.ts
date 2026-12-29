import { afterEach, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ run: vi.fn(), binary: vi.fn() }))
vi.mock('child_process', () => ({ execSync: mocks.run, execFileSync: mocks.run }))
vi.mock('fs', () => ({ mkdirSync: vi.fn() }))
vi.mock('module', () => ({ createRequire: () => mocks.binary }))

afterEach(() => {
  vi.resetModules()
  vi.resetAllMocks()
})

const options = { webmPath: 'video input.webm', outputDir: 'clips', name: 'short-return', fps: 60 }

it('pins both the full clip and preview to NVENC device 0', async () => {
  mocks.binary.mockReturnValue('ffmpeg-static.exe')
  const { encodeFrames } = await import('../encode')
  encodeFrames(options)
  expect(mocks.run).toHaveBeenCalledTimes(2)
  for (const [binary, args] of mocks.run.mock.calls) {
    expect(binary).toBe('ffmpeg-static.exe')
    expect(args).toContain(options.webmPath)
    expect(args.slice(args.indexOf('-c:v'), args.indexOf('-c:v') + 4)).toEqual(['-c:v', 'h264_nvenc', '-gpu', '0'])
  }
})

it('reports a missing encoder dependency before attempting any encode', async () => {
  mocks.binary.mockImplementation(() => { throw new Error('ffmpeg-static not installed') })
  const { encodeFrames } = await import('../encode')
  expect(() => encodeFrames(options)).toThrow('ffmpeg-static not installed')
  expect(mocks.run).not.toHaveBeenCalled()
})
