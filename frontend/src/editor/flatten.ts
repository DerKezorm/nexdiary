/**
 * What a page of the diary may hold, as Markdown: paragraphs, subheadings, quotes, lists, bold and italic, line
 * breaks. Everything else that Markdown knows is turned into plain text before the editor sees it (or dropped, where
 * it is nothing but form):
 *
 * - **raw HTML** (`<img src=x onerror=…>`) becomes the text it is written with, never an element;
 * - **links and pictures** become their words (`[a](javascript:…)` is "a"); a picture is never loaded from anywhere.
 *   The one exception is a paragraph of nothing but `![caption](photo:<id>)` at the top of the page: the person's own
 *   photo as a block of its own (`photo.ts`). `photo:` is no address a browser could load; the server keeps only ids of
 *   the person's own photos of the day. A cut after the id (`#crop=…&rot=…`) stays when it is exactly the canonical
 *   form (`lib/textPhoto.ts`); any other fragment is dropped and the photo stays, whole;
 * - the one link a page keeps is a person from nexfolk mentioned in it, `[name](nexfolk:<id>)` with plain words
 *   (`mention.ts`, V33): no address a browser could follow; where it leads, the page decides when it is shown;
 * - code becomes text, a heading of any level a subheading, a dividing line nothing.
 *
 * Pure functions on the Markdown tree (mdast), so they are tested without a browser. The same pass runs on what is
 * loaded, on what is pasted as Markdown and on what an assistant writes later.
 */

import { cutOfAddress, formatFragment } from '../lib/textPhoto'

export type MdNode = {
  type: string
  value?: string
  depth?: number
  alt?: string | null
  children?: MdNode[]
  [key: string]: unknown
}

const KEPT = new Set(['root', 'paragraph', 'heading', 'blockquote', 'list', 'listItem', 'text', 'strong', 'emphasis', 'break'])
/** Nodes that hold blocks: a stray inline node inside them is put into a paragraph. */
const HOLDS_BLOCKS = new Set(['root', 'blockquote', 'listItem'])
const BLOCKS = new Set(['paragraph', 'heading', 'blockquote', 'list', 'diaryPhoto'])
/** The one address a picture may have: a photo of the person, by its id, with a fragment perhaps (read strictly). */
const PHOTO_URL = /^photo:([0-9a-f]{32})(#.*)?$/s
/** The one address a link may have: a person from nexfolk, by the id of the contact. */
const MENTION_URL = /^nexfolk:([A-Za-z0-9_-]{1,64})$/
/** The longest name a mention keeps. */
export const MENTION_NAME_MAX = 200
/** Form without words: gone. */
const DROPPED = new Set(['thematicBreak', 'definition', 'footnoteDefinition', 'yaml', 'toml'])

function textOf(node: MdNode): string {
  if (typeof node.value === 'string') return node.value
  if (node.type === 'image' || node.type === 'imageReference') return node.alt ?? ''
  return (node.children ?? []).map(textOf).join('')
}

/** The node as one or more allowed nodes. */
function clean(node: MdNode, parent: string): MdNode[] {
  if (DROPPED.has(node.type)) return []
  if (node.type === 'paragraph' && parent === 'root' && node.children?.length === 1) {
    const only = node.children[0]
    const address = only.type === 'image' && typeof only.url === 'string' ? PHOTO_URL.exec(only.url) : null
    if (address) {
      const cut = formatFragment(cutOfAddress(address[2])).slice(1)
      const photo: MdNode = { type: 'diaryPhoto', id: address[1], alt: only.alt ?? '' }
      return [cut ? { ...photo, cut } : photo]
    }
  }
  if (KEPT.has(node.type)) {
    const out: MdNode = { ...node }
    if (node.type === 'heading') out.depth = 2
    if (node.children) out.children = cleanChildren(node.children, node.type)
    return [out]
  }
  // A person mentioned: plain words and the address of a contact, nothing else.
  if (node.type === 'link' && typeof node.url === 'string') {
    const person = MENTION_URL.exec(node.url)
    const name = textOf(node).replace(/\s+/g, ' ').trim()
    const plain = (node.children ?? []).every((child) => child.type === 'text')
    if (person && plain && name && name.length <= MENTION_NAME_MAX) {
      const mention: MdNode = { type: 'diaryMention', id: person[1], name }
      return HOLDS_BLOCKS.has(parent) ? [{ type: 'paragraph', children: [mention] }] : [mention]
    }
  }
  // Links keep their words, with whatever bold or italic they had inside.
  if ((node.type === 'link' || node.type === 'linkReference') && node.children) return cleanChildren(node.children, parent)
  const words = textOf(node)
  if (!words) return []
  if (HOLDS_BLOCKS.has(parent)) return [{ type: 'paragraph', children: [{ type: 'text', value: words }] }]
  return [{ type: 'text', value: words }]
}

function cleanChildren(children: MdNode[], parent: string): MdNode[] {
  const out = children.flatMap((child) => clean(child, parent))
  if (!HOLDS_BLOCKS.has(parent)) return out
  // Inline nodes left directly in a block container (a link at the top) go into a paragraph of their own.
  const blocks: MdNode[] = []
  let loose: MdNode[] = []
  const flush = () => {
    if (loose.length) blocks.push({ type: 'paragraph', children: loose })
    loose = []
  }
  for (const child of out) {
    if (BLOCKS.has(child.type)) {
      flush()
      blocks.push(child)
    } else loose.push(child)
  }
  flush()
  return blocks
}

/** The tree with only what a page may hold. */
export function flatten(tree: MdNode): MdNode {
  return { ...tree, children: cleanChildren(tree.children ?? [], 'root') }
}

/** The same as a remark plugin (``unified().use(remarkFlatten)``): changes the tree in place. */
export function remarkFlatten() {
  return (tree: MdNode) => {
    tree.children = flatten(tree).children
  }
}
