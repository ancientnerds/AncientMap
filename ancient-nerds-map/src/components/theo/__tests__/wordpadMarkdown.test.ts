/** @vitest-environment jsdom */
import { Editor } from '@tiptap/core'
import StarterKit from '@tiptap/starter-kit'
import { expect, it } from 'vitest'

import { htmlToMarkdown, markdownToHtml } from '../wordpadMarkdown'

/** What the editor makes of a stored block. */
function load(markdown: string): string {
  const editor = new Editor({
    extensions: [StarterKit.configure({ trailingNode: false, link: { protocols: ['site'] } })],
    content: markdownToHtml(markdown),
  })
  const html = editor.getHTML()
  editor.destroy()
  return html
}

it.each([
  ['a nested list', '<ul><li><p>one</p><ul><li><p>two</p></li></ul></li><li><p>three</p></li></ul>', '- one\n  - two\n- three'],
  ['a paragraph after a list', '<ul><li><p>one</p></li></ul><p>after</p>', '- one\n\nafter'],
  ['two paragraphs of a quote', '<blockquote><p>one</p><p>two</p></blockquote>', '> one\n>\n> two'],
  ['a list in a quote', '<blockquote><ul><li><p>one</p></li><li><p>two</p></li></ul></blockquote>', '> - one\n> - two'],
  ['a break inside an item', '<ul><li><p>one<br>two</p></li></ul>', '- one\n  two'],
  ['a break inside a quote', '<blockquote><p>one<br>two</p></blockquote>', '> one\n> two'],
  ['a no-break space', '<p>1&nbsp;000 tonnes</p>', '1\u00a0000 tonnes'],
])('stores and reads back %s', (_name, html, markdown) => {
  expect(htmlToMarkdown(html)).toBe(markdown)
  expect(load(markdown)).toBe(html)
})

it.each([
  'A **bold *and italic* claim**, *one* more and ***both*** [1].',
  '[Survey](https://a.example/survey) and [site](site:abc) [2].',
  '## The *quarry*',
  '#### A deep heading stays text',
  '1. first\n2. second',
  'a < b & c > d "q"',
  '- 5 * 3\n- 4 * 2',
  '- one\n\n- a list of its own',
  '[text](https://a.example "title")',
])('keeps %j', markdown => {
  expect(htmlToMarkdown(load(markdown))).toBe(markdown)
})
