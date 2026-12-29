/**
 * wordpadMarkdown — markdown <-> HTML converters for per-block TipTap editors.
 *
 * Each function operates on ONE block at a time (paragraph / heading / list /
 * blockquote) — never on a whole paper. Both directions know the same small set:
 * what the editor can show is what it stores and reads back. Anything else
 * stays visible as its markdown text.
 *
 * Citation markers like `[1]` pass through as literal text (no rule matches
 * them). Links keep their href, `site:` and the video protocols included.
 */

import { defaultUrlTransform } from 'react-markdown'

/** Links of a paper to a site or a video (TheoReportOverlay resolves them). */
export const PAPER_LINK = /^(?:site|lyra-video|youtube):/

/** For every ReactMarkdown that shows a paper: its own rule empties these links. */
export function paperUrlTransform(url: string): string {
  return PAPER_LINK.test(url) ? url : defaultUrlTransform(url)
}

const HEADING = /^(#{1,3}) (.+)$/
const QUOTE = /^&gt; ?/
const BULLET = /^[-*] (?=.)/
const INDENT = /^[ \t]+/

export function markdownToHtml(md: string): string {
  return blocksToHtml(md
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .split('\n'))
}

function blocksToHtml(lines: string[]): string {
  let html = ''
  let next = 0
  const take = (belongs: (line: string) => boolean) => {
    const start = next
    while (next < lines.length && belongs(lines[next])) next++
    return lines.slice(start, next)
  }
  while (next < lines.length) {
    const line = lines[next]
    const heading = line.match(HEADING)
    if (!line.trim()) next++
    else if (heading) {
      html += `<h${heading[1].length}>${inlineToHtml(heading[2])}</h${heading[1].length}>`
      next++
    } else if (QUOTE.test(line)) {
      const quoted = take(l => QUOTE.test(l)).map(l => l.replace(QUOTE, ''))
      html += `<blockquote>${blocksToHtml(quoted)}</blockquote>`
    } else if (BULLET.test(line)) {
      html += listToHtml(take(l => BULLET.test(l) || (INDENT.test(l) && !!l.trim())))
    } else {
      const text = take(l => !!l.trim() && ![HEADING, QUOTE, BULLET].some(rule => rule.test(l)))
      html += `<p>${inlineToHtml(text.join('\n'))}</p>`
    }
  }
  return html
}

/** Bullet lines. The indented lines below one continue its text or nest a list. */
function listToHtml(lines: string[]): string {
  let items = ''
  let next = 0
  while (next < lines.length) {
    const text = [lines[next++].replace(BULLET, '')]
    const below: string[] = []
    while (next < lines.length && !BULLET.test(lines[next])) below.push(lines[next++])
    const indent = below[0]?.match(INDENT)?.[0].length ?? 0
    const inner = below.map(l => l.slice(Math.min(indent, l.length - l.trimStart().length)))
    while (inner.length && !BULLET.test(inner[0])) text.push(inner.shift()!)
    items += `<li>${inlineToHtml(text.join('\n'))}${inner.length ? listToHtml(inner) : ''}</li>`
  }
  return `<ul>${items}</ul>`
}

function inlineToHtml(text: string): string {
  return text
    // Images ![alt](url) — must run before the link rule so ! is seen first
    .replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, '<img src="$2" alt="$1" />')
    .replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>')
    // A link with a title stays text: the editor has no place for the title.
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2">$1</a>')
    .replace(/\n/g, '<br>')
}

/** The markdown of what the editor holds (`editor.getHTML()`), without the outer
 *  whitespace: the server keeps the gaps around a block (theo_blocks.apply_block_edit). */
export function htmlToMarkdown(html: string): string {
  return blocksToMarkdown(new DOMParser().parseFromString(html, 'text/html').body).trim()
}

function blocksToMarkdown(parent: Element): string {
  return [...parent.children].map(blockToMarkdown).filter(Boolean).join('\n\n')
}

function blockToMarkdown(el: Element): string {
  switch (el.tagName) {
    case 'H1':
    case 'H2':
    case 'H3':
      return `${'#'.repeat(Number(el.tagName[1]))} ${inlineToMarkdown(el).replace(/\n/g, ' ')}`
    case 'BLOCKQUOTE':
      return blocksToMarkdown(el).split('\n').map(line => (line ? `> ${line}` : '>')).join('\n')
    case 'UL':
      return [...el.children].map(itemToMarkdown).join('\n')
    default:
      return inlineToMarkdown(el)
  }
}

function itemToMarkdown(item: Element): string {
  const text = [...item.children]
    .map((el, i) => (i === 0 ? '' : el.tagName === 'UL' ? '\n' : '\n\n') + blockToMarkdown(el))
    .join('')
  return `- ${text.replace(/\n(?=.)/g, '\n  ')}`
}

function inlineToMarkdown(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? ''
  const el = node as Element
  if (el.tagName === 'BR') return '\n'
  if (el.tagName === 'IMG') return `![${el.getAttribute('alt') ?? ''}](${el.getAttribute('src')})`
  const text = [...el.childNodes].map(inlineToMarkdown).join('')
  switch (el.tagName) {
    case 'STRONG': return `**${text}**`
    case 'EM': return `*${text}*`
    case 'A': return `[${text}](${el.getAttribute('href')})`
    default: return text
  }
}

/** Whether the editor holds other text than when it was loaded. */
export function isDirty(editorHtml: string, loadedHtml: string): boolean {
  return htmlToMarkdown(editorHtml) !== htmlToMarkdown(loadedHtml)
}
