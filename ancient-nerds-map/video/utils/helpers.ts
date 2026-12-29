/**
 * Shared helpers for video scene scripts.
 */

import type { Page } from 'puppeteer'

export const DEFAULT_FPS = 24
export const GLOBE_CANVAS = '.globe-container canvas'
export const MAPBOX_CANVAS = '.mapbox-globe-container canvas'
export const NO_FRAME_MS = 30_000
const TILE_WAIT_MS = 10_000
const TILE_POLL_MS = 25

/** Page-side waits shared by stream recording and exact studio frame grabs. */
export const TWO_FRAMES = `new Promise(function(resolve, reject) {
  var timer = setTimeout(function() {
    reject(new Error('no animation frame for ${NO_FRAME_MS / 1000} s: the page is not drawing'));
  }, ${NO_FRAME_MS});
  requestAnimationFrame(function() { requestAnimationFrame(function() { clearTimeout(timer); resolve(); }); });
})`

/** Resolve true if the page had to redraw after tile loading. Timers use wall time. */
export const WAIT_FOR_TILES = `(async function() {
  var polls = 0;
  while (!window.__DEMO.mapboxTilesLoaded()) {
    if (++polls > ${TILE_WAIT_MS / TILE_POLL_MS}) throw new Error('Mapbox tiles did not load within ${TILE_WAIT_MS / 1000} s for this frame');
    await new Promise(function(r) { setTimeout(r, ${TILE_POLL_MS}); });
  }
  if (polls > 0) await ${TWO_FRAMES};
  return polls > 0;
})()`

/**
 * Flush 2 RAFs so the Three.js renderer catches up after state changes.
 * Call this after any awaited demo API call (setFilterMode, setSatellite, etc.)
 * but before capture() so the first captured frame shows the new state.
 */
export async function settle(page: Page): Promise<void> {
  await page.evaluate(TWO_FRAMES)
}

