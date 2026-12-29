/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { GEOLOGICAL_LAYER_KEYS, type GeologicalLayerKey } from '../../../../config/geologicalLayers'
import { usePaleoshoreline } from '../../../../hooks/globe/usePaleoshoreline'
import { GeologicalLayersSection } from '../GeologicalLayersSection'

const forEveryLayer = <T,>(value: T) =>
  Object.fromEntries(GEOLOGICAL_LAYER_KEYS.map(key => [key, value])) as Record<GeologicalLayerKey, T>

let root: Root
/** The level the globe draws, as Globe.tsx reads it. */
let drawnLevel: number

/** The panel wired to the hook in the same way as in Globe.tsx. */
function Panel() {
  const paleo = usePaleoshoreline({ initialVisible: true })
  drawnLevel = paleo.seaLevel
  return (
    <GeologicalLayersSection
      isOpen onClose={() => {}} height={400} onHeightChange={() => {}} width={300} onWidthChange={() => {}}
      position={{ x: 0, y: 0 }} onPositionChange={() => {}}
      paleoshorelineVisible={paleo.paleoshorelineVisible} onPaleoshorelineToggle={paleo.togglePaleoshoreline}
      isLoadingPaleoshoreline={false} seaLevel={paleo.seaLevel} sliderSeaLevel={paleo.sliderSeaLevel}
      onSeaLevelChange={paleo.setSeaLevel} onSliderSeaLevelChange={paleo.setSliderSeaLevel}
      replaceCoastlines={false} onReplaceCoastlinesChange={() => {}}
      geologicalLayers={forEveryLayer(false)} onGeologicalLayerToggle={() => {}} isLoadingGeological={{}}
      currentTimeStep={forEveryLayer(0)} onTimeStepChange={() => {}} showMapbox={false}
    />
  )
}

const field = () => document.querySelector<HTMLInputElement>('.sea-level-input')!
const slider = () => document.querySelector<HTMLInputElement>('.sea-level-slider')!
const levels = () => ({ field: field().value, slider: slider().value, drawn: drawnLevel })
const both = (level: number) => ({ field: String(level), slider: String(level), drawn: level })

/** The browser changes the element first and then fires `input`. */
const enter = (input: HTMLInputElement, text: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, text)
  input.dispatchEvent(new Event('input', { bubbles: true }))
})
const leave = (input: HTMLInputElement) =>
  act(async () => { input.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
const key = (input: HTMLInputElement, type: 'keydown' | 'keyup', name: string) =>
  act(async () => { input.dispatchEvent(new KeyboardEvent(type, { key: name, bubbles: true })) })

beforeEach(async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<Panel />))
  expect(levels()).toEqual(both(-120))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

it('leaves the field empty while a new level is typed instead of putting -1 there', async () => {
  // A lone minus sign reads as an empty value in a number field.
  await enter(field(), '')
  expect(field().value).toBe('')
  await enter(field(), '-8')
  expect(field().value).toBe('-8')
  await enter(field(), '-80')
  await leave(field())
  expect(levels()).toEqual(both(-80))
})

it('moves the slider along with the typed level and draws it on Enter', async () => {
  await enter(field(), '-80')
  expect(levels()).toEqual({ field: '-80', slider: '-80', drawn: -120 })
  await key(field(), 'keydown', 'Enter')
  expect(levels()).toEqual(both(-80))
})

it('steps from the typed level with the minus button', async () => {
  await enter(field(), '-80')
  await leave(field())
  await act(async () => document.querySelector<HTMLButtonElement>('.sea-level-btn')!.click())
  expect(levels()).toEqual(both(-81))
})

it.each([
  ['leaving the field', () => leave(field())],
  ['Enter', () => key(field(), 'keydown', 'Enter')],
])('keeps the drawn level when %s with nothing in it', async (_, finish) => {
  await enter(field(), '-1')
  await enter(field(), '')
  await finish()
  expect(levels()).toEqual(both(-120))
})

it('keeps the drawn level when the field is only passed through', async () => {
  await leave(field())
  expect(levels()).toEqual(both(-120))
})

it('reads the number the field shows', async () => {
  await enter(field(), '-1e2')
  await key(field(), 'keydown', 'Enter')
  expect(levels()).toEqual(both(-100))
})

it.each([['-200', -150], ['5', -1], ['0', -1], ['-80.6', -80]])('commits %s as %i', async (text, level) => {
  await enter(field(), text)
  await leave(field())
  expect(levels()).toEqual(both(level))
})

it('draws the level chosen on the slider with the keyboard', async () => {
  await enter(slider(), '-119')
  expect(drawnLevel).toBe(-120)
  await key(slider(), 'keyup', 'ArrowRight')
  expect(levels()).toEqual(both(-119))
})

it('draws the level when the slider loses focus before the key is released', async () => {
  await enter(slider(), '-119')
  await leave(slider())
  expect(levels()).toEqual(both(-119))
})

it('still waits for the mouse button before it draws a dragged level', async () => {
  await enter(slider(), '-60')
  expect(levels()).toEqual({ field: '-60', slider: '-60', drawn: -120 })
  await act(async () => { slider().dispatchEvent(new MouseEvent('mouseup', { bubbles: true })) })
  expect(levels()).toEqual(both(-60))
})
