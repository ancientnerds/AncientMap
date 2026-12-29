/** @vitest-environment jsdom */
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MapboxWarning } from '../MapboxWarning'

let root: Root

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

it('shows its message until it is closed or no longer true', () => {
  const close = vi.fn()
  const render = (visible: boolean) => act(() => root.render(
    <MapboxWarning visible={visible} message="Map style could not be loaded" onDismiss={close} />,
  ))
  render(true)
  expect(document.querySelector('.mapbox-offline-warning span')?.textContent).toBe('Map style could not be loaded')
  expect(document.querySelector('.mapbox-warning-btn')).toBeNull()
  act(() => document.querySelector<HTMLButtonElement>('.mapbox-warning-close')!.click())
  expect(close).toHaveBeenCalledOnce()
  render(false)
  expect(document.querySelector('.mapbox-offline-warning')).toBeNull()
})

// No render test reaches Globe: it needs WebGL, the data and the whole page.
it('is shown by the globe where the map would be on screen', () => {
  const globe = readFileSync('src/components/Globe.tsx', 'utf-8')
  expect(globe).toContain('setStyleFailed: setMapStyleFailed,')
  expect(globe).toContain('visible={mapStyleFailed && zoom >= TRANSITION_POINT && !showMapboxOfflineWarning}')
  expect(globe).toContain('onDismiss={() => setMapStyleFailed(false)}')
})
