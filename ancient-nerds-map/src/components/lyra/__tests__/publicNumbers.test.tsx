/**
 * What Lyra's public texts say about her reach. The empires and channels are compared with
 * the data the chat reads. The database has no copy here, so the site count is compared
 * with the count that lyra.html gives to search engines.
 *
 * @vitest-environment jsdom
 */

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, type ReactElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import LyraChatModal from '../../LyraChatModal'
import LyraProfileModal from '../../LyraProfileModal'
import LyraWelcome from '../LyraWelcome'
import { CHAT_REACH } from '../../../types/pipeline'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const read = (path: string) => readFileSync(resolve(process.cwd(), path), 'utf8')
const KNOWN_SITES = 1_759_716

let root: Root | null = null

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('/contributions/lyra/stats')
    ? new Response(JSON.stringify({ total_sites_known: KNOWN_SITES }))
    : new Response('{}', { status: 503 })))
})

afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function textOf(element: ReactElement) {
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(element))
  return document.body.textContent!
}

it('counts the empires and channels the chat reads', () => {
  const { polities } = JSON.parse(read('src/data/seshat/polities.json'))
  expect(CHAT_REACH.empires).toBe(Object.keys(polities).length)
  expect(CHAT_REACH.channels).toBe(JSON.parse(read('../pipeline/lyra/channels.json')).length)
})

it('gives the site count of lyra.html', () => {
  const counts = [...read('lyra.html').matchAll(/([\d.]+)(?:M| million)\+/g)].map(m => `${m[1]}M+`)
  expect(new Set(counts)).toEqual(new Set([CHAT_REACH.sites]))
})

it('gives the empire count in the text of lyra.html for readers without JavaScript', () => {
  const [, named, more] = read('lyra.html').match(/Historical empires[^<]* — ([^<]+), and (\d+) more</)!
  expect(named.split(', ').length + Number(more)).toBe(CHAT_REACH.empires)
})

it('names its reach on the welcome page', async () => {
  const text = await textOf(<LyraWelcome mode="page" contextType="global" onPromptClick={() => {}} disabled={false} />)
  const { sites, empires, channels } = CHAT_REACH
  expect(text).toContain(`${sites} sites·${empires} empires·${channels} channels`)
  expect(text).toContain(`Search ${sites} archaeological sites`)
  expect(text).toContain(`${empires} civilizations with warfare & economy data`)
})

it.each(['page', 'modal'] as const)('names the same site count in the %s greeting', async mode => {
  const text = await textOf(<LyraChatModal isOpen onClose={() => {}} mode={mode} />)
  expect(text).toContain(`I can search ${CHAT_REACH.sites} sites`)
})

it('takes the site count of the profile from the loaded statistics', async () => {
  const text = await textOf(<LyraProfileModal onClose={() => {}} />)
  expect(text).toContain(`Query ${KNOWN_SITES.toLocaleString()} archaeological sites`)
  expect(text).toContain(`Seshat data for ${CHAT_REACH.empires} empires`)
})

it('does not offer an image analysis, which the chat has no input for', async () => {
  const text = await textOf(<LyraProfileModal onClose={() => {}} />)
  expect(text).toContain('Database Search')
  expect(text).not.toMatch(/image analysis|analyze photos/i)
})
