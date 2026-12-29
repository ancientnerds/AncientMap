/** @vitest-environment jsdom */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { markRated } from '../../../analytics/feedback'
import ThumbsFeedback from '../ThumbsFeedback'

vi.mock('../../../analytics', () => ({ track: vi.fn(), pageType: () => 'site' }))

let root: Root
function prompt(target: string) {
  return <ThumbsFeedback prompt="lyra_answer" target={target} question="Helpful?" />
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(() => {
  act(() => root.unmount())
  document.body.replaceChildren()
  localStorage.clear()
  vi.unstubAllGlobals()
})

it('does not mute an unrated target after viewing a rated one', () => {
  markRated('lyra_answer', 'old')
  act(() => root.render(prompt('old')))
  expect(document.querySelector('button')).toBeNull()
  act(() => root.render(prompt('next')))
  expect(document.querySelector('button')).not.toBeNull()
})

it('never carries an open comment into a different answer', () => {
  act(() => root.render(prompt('old')))
  act(() => document.querySelector<HTMLButtonElement>('[aria-label="No"]')!.click())
  expect(document.querySelector('form')).not.toBeNull()
  act(() => root.render(prompt('next')))
  expect(document.querySelector('form')).toBeNull()
  expect(document.querySelector('[aria-label="Yes"]')).not.toBeNull()
})

it('labels each comment input independently when two answers are rated', () => {
  act(() => root.render(<>{prompt('first')}{prompt('second')}</>))
  act(() => document.querySelectorAll<HTMLButtonElement>('[aria-label="No"]').forEach(button => button.click()))
  const labels = document.querySelectorAll('label')
  expect(labels).toHaveLength(2)
  expect(labels[0].htmlFor).not.toBe(labels[1].htmlFor)
  expect(labels[1].control).toBe(labels[1].closest('form')?.querySelector('input'))
})
