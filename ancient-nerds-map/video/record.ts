/**
 * Main video recording orchestrator.
 *
 * Starts a Vite dev server, launches Puppeteer with the globe in demo mode,
 * runs each scene script, captures via canvas stream, then encodes to MP4.
 *
 * Usage: npx tsx video/record.ts [scene-name]
 *   If scene-name is provided, only that scene is recorded.
 *   Otherwise, all scenes are recorded.
 */

import { spawn, execSync, type ChildProcess } from 'child_process'
import { join, dirname } from 'path'
import { fileURLToPath } from 'url'
import { mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'fs'
import puppeteer, { type Browser, type Page } from 'puppeteer'
import { nvidiaProblem } from '../../video/src/gpu.js'
import type { CameraState, DemoAPI } from '../src/utils/demoApi'
import type { ScreenPoint } from '../src/utils/screenPoint'

// Scene imports
import { heroScene } from './scenes/hero.js'
import { globeOverviewScene } from './scenes/globe-overview.js'
import { filtersScene } from './scenes/filters.js'
import { empiresScene } from './scenes/empires.js'
import { toolsScene } from './scenes/tools.js'
import { regionalToursScene } from './scenes/regional-tours.js'
import { empireSpotlightsScene } from './scenes/empire-spotlights.js'
import { dataStoriesScene } from './scenes/data-stories.js'
import { brollScene } from './scenes/b-roll.js'
import { siteShortScenes } from './scenes/site-short.js'
import { studioGlobeScenes } from './scenes/studio-globe.js'
import { studioMapboxScenes } from './scenes/studio-mapbox.js'
import { pageRenderer } from './scenes/studio-frames.js'
import { encodeScene } from './utils/encode.js'
import { bindRecorderFunctions, injectTimeControl, StreamRecorder } from './utils/capture.js'
import { DEFAULT_FPS } from './utils/helpers.js'

const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

export interface SceneContext {
  page: Page
  demo: DemoAPI
  /** Fire a demo command without waiting for completion */
  fire: (code: string) => void
  recorder: StreamRecorder
  fps: number
}

export interface SceneDefinition {
  name: string
  /** seconds; a function when the length depends on the scene input (site shorts) */
  duration: number | (() => number)
  resolution: 'hero' | 'section' | 'tool' | 'short'
  /** Canvas to record; defaults to the Three.js globe. Mapbox scenes pass the Mapbox canvas. */
  canvasSelector?: string
  /** Wall-clock ms to wait per captured frame so MediaRecorder keeps up (portrait scenes need ~40). */
  frameYieldMs?: number
  /** Mapbox scenes: hold each frame until every tile of the current view is loaded. */
  waitForTiles?: boolean
  /**
   * The scene writes its own exact frames (scenes/studio-frames.ts) instead of the
   * MediaRecorder stream: no WebM and no encode step here (studio captures).
   */
  grabsFrames?: boolean
  run: (ctx: SceneContext) => Promise<void>
}

const ALL_SCENES: SceneDefinition[] = [
  ...heroScene,
  ...globeOverviewScene,
  ...filtersScene,
  ...empiresScene,
  ...toolsScene,
  ...regionalToursScene,
  ...empireSpotlightsScene,
  ...dataStoriesScene,
  ...brollScene,
  ...siteShortScenes,
  ...studioGlobeScenes,
  ...studioMapboxScenes,
]

/**
 * CLI flags. Positional = scene name.
 *   --portrait        1080×1920 viewport (site shorts)
 *   --input <path>    site.json for the site-short scenes (exposed as SITE_SHORT_INPUT) or the
 *                     studio scene input of pipeline/studio/capture/globe.py (STUDIO_SCENE_INPUT)
 *   --out <dir>       where the MP4s go (default: public/landing/video)
 *   --batch <path>    JSON [{input, out, completed?}, ...]: record many sites in ONE browser
 *                     session (saves the Vite start, the Chrome launch and the
 *                     first globe load per site, ~1 min each)
 *   --fps <n>         capture/encode rate (default 24; shorts use 60)
 */
interface RecordTarget {
  input: string
  out: string
  /** Fresh path for the input name once all scenes succeeded (pipeline/video/orchestrator.py). */
  completed?: string
}

type RecordArgs = { scene?: string; portrait: boolean; input?: string; out?: string; batch?: string; fps: number }

function parseArgs(argv: string[]): RecordArgs {
  const result: RecordArgs = { portrait: false, fps: DEFAULT_FPS }
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    const readValue = () => {
      const value = argv[++i]
      if (!value?.trim() || value.startsWith('--')) throw new Error(`${a} needs a value`)
      return value
    }
    if (a === '--portrait') result.portrait = true
    else if (a === '--input') result.input = readValue()
    else if (a === '--out') result.out = readValue()
    else if (a === '--batch') result.batch = readValue()
    else if (a === '--fps') {
      result.fps = Number(readValue())
      if (!Number.isFinite(result.fps) || result.fps <= 0) throw new Error('--fps must be positive and finite')
    } else if (!a.startsWith('--')) result.scene = a
  }
  return result
}

const DEV_SERVER_PORT = 5199  // High port to avoid conflicts
const DEV_SERVER_URL = `http://localhost:${DEV_SERVER_PORT}`
const GLOBE_URL = `${DEV_SERVER_URL}/globe.html?demo=1`

async function startDevServer(): Promise<ChildProcess> {
  console.log('Starting Vite dev server...')

  // --strictPort: a dev server left running on the port (an interrupted take) must fail this
  // start, not silently serve the page from an older checkout while Vite moves to the next port
  const vite = spawn('npm', ['run', 'dev', '--', '--port', String(DEV_SERVER_PORT), '--strictPort'], {
    cwd: join(__dirname, '..'),
    stdio: ['pipe', 'pipe', 'pipe'],
    shell: true,
    // no HMR / file watching while recording (vite.config.ts): a reload mid-take destroys the capture
    env: { ...process.env, VIDEO_RECORD: '1' },
  })

  // Wait for server to be ready
  await new Promise<void>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('Dev server startup timed out')), 30000)

    vite.stdout?.on('data', (data: Buffer) => {
      const text = data.toString()
      if (text.includes('Local:') || text.includes('ready in')) {
        clearTimeout(timeout)
        resolve()
      }
    })

    vite.on('error', (err) => {
      clearTimeout(timeout)
      reject(err)
    })
  })

  console.log(`Dev server running at ${DEV_SERVER_URL}`)
  return vite
}

async function launchBrowser(portrait: boolean): Promise<{ browser: Browser; page: Page }> {
  console.log(`Launching Puppeteer (${portrait ? '1080x1920' : '1920x1080'})...`)
  const width = portrait ? 1080 : 1920
  const height = portrait ? 1920 : 1080

  const browser = await puppeteer.launch({
    // Headless on purpose: the studio runs with the screen asleep or locked (owner, 2026-10-02).
    // WebGL still draws on the NVIDIA through the d3d11 ANGLE flags below.
    headless: true,
    protocolTimeout: 900_000,  // 15 minutes: globe loading + a capture chunk with tile waits
    args: [
      '--use-angle=d3d11',
      // Hybrid laptop: without this Chrome renders the globe on the integrated
      // GPU while the RTX 3080 idles (checked with nvidia-smi, 17.09.).
      '--force_high_performance_gpu',
      '--force-high-performance-gpu',
      '--enable-gpu-rasterization',
      '--enable-zero-copy',
      '--ignore-gpu-blocklist',
      '--enable-webgl',
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--disable-web-security',
      `--window-size=${width},${height}`,
      // Compositor stability:
      '--run-all-compositor-stages-before-draw',
      '--disable-gpu-vsync',
      '--disable-frame-rate-limit',
      '--disable-backgrounding-occluded-windows',
      '--disable-renderer-backgrounding',
      '--enable-features=WebRTCPipeWireCapturer',
    ],
    defaultViewport: {
      width,
      height,
    },
  })

  const page = await browser.newPage()
  page.on('console', (msg) => {
    const text = msg.text()
    const tagged = text.startsWith('[DemoAPI]') || text.startsWith('[TimeControl]') || text.startsWith('[StreamRecorder]')
    if (tagged || msg.type() === 'error' || msg.type() === 'warn') {
      const url = msg.location()?.url
      console.log(`  browser[${msg.type()}]:`, text.slice(0, 300), url ? `(${url.slice(0, 160)})` : '')
    }
  })
  page.on('pageerror', (err) => console.log('  browser[pageerror]:', String(err).slice(0, 300)))
  await loadGlobe(page)
  return { browser, page }
}

/** Navigate to the globe and wait until demo API reports ready. */
async function loadGlobe(page: Page): Promise<void> {
  console.log(`Navigating to ${GLOBE_URL}`)
  // 'load', not 'networkidle0': a Mapbox scene keeps tiles streaming, so the
  // reload between scenes never went network-idle and timed out. Readiness
  // is polled through the demo API below anyway.
  await page.goto(GLOBE_URL, { waitUntil: 'load', timeout: 60000 })

  console.log('Waiting for globe to be ready...')
  const readyTimeout = 120_000
  const startTime = Date.now()
  let ready = false

  while (!ready && Date.now() - startTime < readyTimeout) {
    const status = await page.evaluate(`(function() {
      var d = window.__DEMO;
      if (!d) return 'no __DEMO yet';
      if (d.isReady && d.isReady()) return 'READY';
      return 'waiting (demo API registered, globe loading...)';
    })()`).catch(() => 'evaluate failed')

    if (status === 'READY') {
      ready = true
    } else {
      const elapsed = Math.round((Date.now() - startTime) / 1000)
      process.stdout.write(`\r  [${elapsed}s] ${status}`)
      await new Promise(r => setTimeout(r, 1000))
    }
  }
  console.log('')

  if (!ready) {
    throw new Error('Globe did not become ready within timeout. Check if WebGL works in this Chrome instance.')
  }

  console.log('Globe is ready!')
}

/**
 * Get the DemoAPI proxy that calls into the page context.
 */
function createDemoProxy(page: Page): DemoAPI {
  // Use string evaluation to avoid tsx/esbuild __name injection into browser context
  const evalDemo = (code: string) => page.evaluate(code) as Promise<void>

  return {
    flyTo: (lng, lat) => evalDemo(`window.__DEMO.flyTo(${lng}, ${lat})`),
    setZoom: (d) => evalDemo(`window.__DEMO.setZoom(${d})`),
    smoothZoom: (from, to, ms) => evalDemo(`window.__DEMO.smoothZoom(${from}, ${to}, ${ms})`),
    setAutoRotate: (on) => evalDemo(`window.__DEMO.setAutoRotate(${on})`),
    setFlyToDuration: (ms) => evalDemo(`window.__DEMO.setFlyToDuration(${ms})`),
    setCameraPose: (lng, lat, d) => evalDemo(`window.__DEMO.setCameraPose(${lng}, ${lat}, ${d})`),
    setFilterMode: (mode) => evalDemo(`window.__DEMO.setFilterMode("${mode}")`),
    setAgeRange: (min, max) => evalDemo(`window.__DEMO.setAgeRange(${min}, ${max})`),
    setSelectedSources: (ids) => evalDemo(`window.__DEMO.setSelectedSources(${JSON.stringify(ids)})`),
    loadSources: (ids) => evalDemo(`window.__DEMO.loadSources(${JSON.stringify(ids)})`),
    setVectorLayer: (layer, vis) => evalDemo(`window.__DEMO.setVectorLayer("${layer}", ${vis})`),
    setSatellite: (on) => evalDemo(`window.__DEMO.setSatellite(${on})`),
    setGeoLabels: (vis) => evalDemo(`window.__DEMO.setGeoLabels(${vis})`),
    showEmpire: (id) => evalDemo(`window.__DEMO.showEmpire("${id}")`),
    hideAllEmpires: () => evalDemo(`window.__DEMO.hideAllEmpires()`),
    setEmpireTimeline: (on) => evalDemo(`window.__DEMO.setEmpireTimeline(${on})`),
    setPaleoshoreline: (vis, sl) => evalDemo(`window.__DEMO.setPaleoshoreline(${vis}${sl !== undefined ? ', ' + sl : ''})`),
    // Site interaction
    selectSite: (name) => evalDemo(`window.__DEMO.selectSite("${name}")`),
    deselectSite: () => evalDemo(`window.__DEMO.deselectSite()`),
    openSitePopup: (name) => evalDemo(`window.__DEMO.openSitePopup("${name}")`),
    closeAllPopups: () => evalDemo(`window.__DEMO.closeAllPopups()`),
    setDemoTooltips: (vis) => evalDemo(`window.__DEMO.setDemoTooltips(${vis})`),
    setDemoPopups: (vis) => evalDemo(`window.__DEMO.setDemoPopups(${vis})`),
    // Mapbox street-level
    enterMapbox: () => evalDemo(`window.__DEMO.enterMapbox()`),
    exitMapbox: () => evalDemo(`window.__DEMO.exitMapbox()`),
    mapboxJumpTo: (lng, lat, zoom, bearing, pitch) => evalDemo(`window.__DEMO.mapboxJumpTo(${lng}, ${lat}, ${zoom}${bearing !== undefined ? ', ' + bearing : ''}${pitch !== undefined ? ', ' + pitch : ''})`),
    setTerrain: (exaggeration) => evalDemo(`window.__DEMO.setTerrain(${exaggeration === null ? 'null' : exaggeration})`),
    mapboxOrbit: (lng, lat, zoom, pitch, b0, b1, ms) => evalDemo(`window.__DEMO.mapboxOrbit(${lng}, ${lat}, ${zoom}, ${pitch}, ${b0}, ${b1}, ${ms})`),
    mapboxWaitIdle: (timeoutMs) => evalDemo(`window.__DEMO.mapboxWaitIdle(${timeoutMs ?? 15000})`),
    setMapboxStyleUrl: (url) => evalDemo(`window.__DEMO.setMapboxStyleUrl(${JSON.stringify(url)})`),
    mapboxPath: (keyframes, ms) => evalDemo(`window.__DEMO.mapboxPath(${JSON.stringify(keyframes)}, ${ms})`),
    mapboxJumpToPathPose: (keyframes, t) => evalDemo(`window.__DEMO.mapboxJumpToPathPose(${JSON.stringify(keyframes)}, ${t})`),
    setMapboxFog: (spec) => evalDemo(`window.__DEMO.setMapboxFog(${JSON.stringify(spec)})`),
    hideMapboxLayers: (pattern) => page.evaluate(`window.__DEMO.hideMapboxLayers(${JSON.stringify(pattern)})`) as Promise<number>,
    setMapboxRasterFade: (ms) => evalDemo(`window.__DEMO.setMapboxRasterFade(${ms})`),
    setMapboxCountryHighlight: (iso2, color) => evalDemo(`window.__DEMO.setMapboxCountryHighlight(${JSON.stringify(iso2)}, ${JSON.stringify(color)})`),
    mapboxTilesLoaded: () => { throw new Error('mapboxTilesLoaded is polled inside the capture loop') },
    // UI control
    hideAllUI: () => evalDemo(`window.__DEMO.hideAllUI()`),
    showUI: () => evalDemo(`window.__DEMO.showUI()`),
    getCameraState: () => page.evaluate('window.__DEMO.getCameraState()') as Promise<CameraState>,
    screenPoint: (lat, lng) => page.evaluate(`window.__DEMO.screenPoint(${lat}, ${lng})`) as Promise<ScreenPoint | null>,
    isReady: () => { throw new Error('Use page.evaluate for isReady') },
    waitUntilReady: () => evalDemo(`window.__DEMO.waitUntilReady()`),
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const requestedScene = args.scene

  const baseDir = __dirname
  const outputDir = args.out ?? join(baseDir, '..', 'public', 'landing', 'video')
  const webmDir = join(baseDir, 'output')

  // One target per site: --batch records many sites without restarting Vite
  // or Chrome, which costs about a minute per site.
  const targets: RecordTarget[] = args.batch
    ? JSON.parse(readFileSync(args.batch, 'utf-8'))
    : [{ input: args.input ?? '', out: outputDir }]
  if (!Array.isArray(targets) || !targets.length) throw new Error('--batch must contain at least one recording target')

  // Ensure output dirs exist
  mkdirSync(webmDir, { recursive: true })
  mkdirSync(outputDir, { recursive: true })

  // Determine which scenes to run
  let scenes = ALL_SCENES
  if (requestedScene) {
    const wanted = requestedScene.split(',')
    scenes = ALL_SCENES.filter(s => wanted.includes(s.name))
    if (scenes.length !== wanted.length) {
      console.error(`Unknown scene(s) in: ${requestedScene}`)
      console.error(`Available scenes: ${ALL_SCENES.map(s => s.name).join(', ')}`)
      process.exit(1)
    }
  }

  let devServer: ChildProcess | null = null
  let browser: Browser | null = null

  try {
    // Start dev server
    devServer = await startDevServer()

    // Launch browser
    const { browser: b, page } = await launchBrowser(args.portrait)
    browser = b
    await bindRecorderFunctions(page)

    // Create demo API proxy
    const demo = createDemoProxy(page)

    // Hide all UI for clean recording
    await demo.hideAllUI()

    // Inject synthetic time control — freezes performance.now() and Date.now()
    // so every frame advances by exactly 1000/fps ms. This eliminates flicker
    // caused by variable deltaTime in the animation loop.
    const fps = args.fps
    console.log('\nInjecting synthetic time control...')
    await injectTimeControl(page, fps)

    const failed: string[] = []

    for (let t = 0; t < targets.length; t++) {
      const target = targets[t]
      const site = target?.input || `batch item ${t + 1}`
      try {
        if (args.batch && (typeof target?.input !== 'string' || !target.input.trim())) {
          throw new Error(`--batch item ${t + 1}: missing input`)
        }
        if (target.input) {
          process.env.SITE_SHORT_INPUT = target.input
          process.env.STUDIO_SCENE_INPUT = target.input
        }
        mkdirSync(target.out, { recursive: true })
        if (targets.length > 1) {
          console.log(`\n${'#'.repeat(60)}`)
          console.log(`# Site ${t + 1}/${targets.length}: ${target.input}`)
          console.log('#'.repeat(60))
        }
        // Record each scene
        for (let i = 0; i < scenes.length; i++) {
          const scene = scenes[i]

          // Reload the globe before every scene but the very first of the run.
          // Without this, Chrome tab throttling + accumulated state from
          // earlier scenes causes later clips to capture static frames.
          if (i > 0 || t > 0) {
            console.log('\nReloading globe for clean state...')
            await loadGlobe(page)
            await demo.hideAllUI()
            // Re-inject time control after page reload
            await injectTimeControl(page, fps)
          }

          // Studio takes report their renderer to globe.py. Streams have no Python GPU check.
          if (!scene.grabsFrames) {
            const problem = nvidiaProblem(await pageRenderer(page))
            if (problem) throw new Error(problem)
          }
          const duration = typeof scene.duration === 'function' ? scene.duration() : scene.duration
          console.log(`\n${'='.repeat(50)}`)
          console.log(`Recording scene: ${scene.name} (${duration}s)`)
          console.log('='.repeat(50))

          // Fresh StreamRecorder per scene; it starts on the scene's first capture()
          // so the setup phase (tiles, poses) never leaks into frame 0.
          const recorder = new StreamRecorder({ fps, canvasSelector: scene.canvasSelector, frameYieldMs: scene.frameYieldMs, waitForTiles: scene.waitForTiles })

          // A camera move must run alongside the capture. Observe rejections immediately
          // and finish every command before the scene can count as a successful take.
          const commands: Promise<unknown>[] = []
          const failures: unknown[] = []
          const ctx: SceneContext = {
            page,
            demo,
            fire: (code) => { commands.push(page.evaluate(code).catch(err => failures.push(err))) },
            recorder,
            fps,
          }

          // Run the scene choreography + capture
          await scene.run(ctx)
          await Promise.all(commands)
          if (failures.length) throw failures[0]
          if (scene.grabsFrames) continue

          // Stop recorder and save WebM
          const webmPath = join(webmDir, `${scene.name}.webm`)
          await recorder.stop(page, webmPath)

          // Encode WebM to MP4
          console.log(`\nEncoding ${scene.name}...`)
          const result = encodeScene(scene.name, webmPath, target.out, duration, fps)
          console.log(`  MP4: ${result.mp4}`)
          console.log(`  Fast: ${result.fast}`)

          // Clean up intermediate WebM
          try {
            unlinkSync(webmPath)
          } catch (err) {
            console.warn(`Could not remove intermediate ${webmPath}`, err)
          }
        }
        if (target.completed !== undefined) writeFileSync(target.completed, target.input, { flag: 'wx' })
      } catch (err) {
        // One bad site must not cost the whole session; the caller sees which failed.
        if (targets.length === 1) throw err
        failed.push(site)
        console.error(`\nSite failed: ${site}\n${String(err).slice(0, 400)}`)
      }
    }

    if (!failed.length) console.log('\n\nAll scenes recorded and encoded!')
    console.log(`Output: ${targets.length > 1 ? targets.length + ' sites' : outputDir}`)
    if (failed.length) {
      console.error(`Failed sites (${failed.length}): ${failed.join(', ')}`)
      process.exitCode = 1
    }

  } finally {
    if (browser) await browser.close()
    killDevServer(devServer)
  }
}

/**
 * Kill the dev server and ALL child processes.
 * On Windows, `child.kill()` only kills the parent npm process,
 * leaving the Vite child alive and eating CPU. Use taskkill /T to
 * kill the entire process tree.
 */
function killDevServer(devServer: ChildProcess | null) {
  if (!devServer?.pid) return
  try {
    if (process.platform === 'win32') {
      execSync(`taskkill /PID ${devServer.pid} /F /T`, { stdio: 'ignore' })
    } else {
      // On Unix, kill the process group
      process.kill(-devServer.pid, 'SIGTERM')
    }
  } catch {
    // Process may already be dead
    devServer.kill()
  }
  console.log('Dev server stopped.')
}

// Also clean up on unexpected exit (Ctrl+C, crashes)
process.on('SIGINT', () => { process.exit(1) })
process.on('SIGTERM', () => { process.exit(1) })

main().catch(err => {
  console.error('Recording failed:', err)
  process.exit(1)
})
