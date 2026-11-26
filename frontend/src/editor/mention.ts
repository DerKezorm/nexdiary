/**
 * A person from nexfolk mentioned in the page (V33, 26.11.2026): a tap on a person in the card "Aus deinen
 * anderen Apps" puts the name into the text where the caret is. In the Markdown it is `[name](nexfolk:<id>)`, the id
 * of the contact in the writer's nexfolk (module verbinden, `people.read`); no address is written: where the page is
 * shown to its writer, the name leads to the contact at the address of the connection of the moment
 * (`lib/mentions.ts`), and without one, or for anybody else, it is the name as text.
 *
 * In the editor the mention is one piece (an atom): it is taken out whole with Backspace, never typed into, and nothing
 * pasted becomes one (`parseDOM` is empty); only a tap in the card puts one in (`insertMention`). `flatten.ts` keeps
 * the form when a page is loaded and turns every other link into its words.
 */
import type { Node as ProseNode } from '@milkdown/kit/prose/model'
import { Selection, TextSelection } from '@milkdown/kit/prose/state'
import type { EditorView } from '@milkdown/kit/prose/view'
import { $nodeSchema } from '@milkdown/kit/utils'

import { MENTION_ID } from '../lib/markdown'
import { MENTION_NAME_MAX } from './flatten'

export const MENTION_NODE = 'diary_mention'

type MentionMarkdown = { id?: string; name?: string }
type Writer = {
  openNode: (type: string, value?: string, props?: Record<string, unknown>) => Writer
  addNode: (type: string, children?: unknown[], value?: string) => Writer
  closeNode: () => Writer
}

export const mentionSchema = $nodeSchema(MENTION_NODE, () => ({
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,
  draggable: false,
  attrs: { id: { default: '', validate: 'string' }, name: { default: '', validate: 'string' } },
  parseDOM: [],
  toDOM: (node: ProseNode) => ['span', { class: 'diary-mention', 'data-mention': node.attrs.id }, node.attrs.name],
  leafText: (node: ProseNode) => node.attrs.name as string,
  parseMarkdown: {
    match: (node: { type: string }) => node.type === 'diaryMention',
    runner: (state, node, type) => {
      const found = node as unknown as MentionMarkdown
      state.addNode(type, { id: found.id ?? '', name: (found.name ?? '').slice(0, MENTION_NAME_MAX) })
    },
  },
  toMarkdown: {
    match: (node: ProseNode) => node.type.name === MENTION_NODE,
    runner: (state, node) => {
      const writer = state as unknown as Writer
      writer.openNode('link', undefined, { url: `nexfolk:${node.attrs.id}`, title: null })
      writer.addNode('text', undefined, node.attrs.name)
      writer.closeNode()
    },
  },
}))

/** Whether a person can be mentioned: an id a mention holds and a name of one line. */
export function mentionable(id: string, name: string): boolean {
  const words = name.replace(/\s+/g, ' ').trim()
  return MENTION_ID.test(id) && words.length > 0 && words.length <= MENTION_NAME_MAX
}

/**
 * Puts a person into the text where the caret is (in place of what is selected there), a space before it where it
 * would stick to a word and one after it, and the caret behind. Without a place to write in (a photo selected, say)
 * at the end of the text, in a new paragraph if the text ends with a photo.
 */
export function insertMention(view: EditorView, id: string, name: string): void {
  const { state } = view
  const type = state.schema.nodes[MENTION_NODE]
  if (!type || !mentionable(id, name)) return
  const mention = type.create({ id, name: name.replace(/\s+/g, ' ').trim() })
  let tr = state.tr
  if (!state.selection.$from.parent.isTextblock) {
    const end = Selection.atEnd(state.doc)
    if (end.$from.parent.isTextblock) tr = tr.setSelection(end)
    else {
      tr = tr.insert(state.doc.content.size, state.schema.nodes.paragraph.create())
      tr = tr.setSelection(TextSelection.create(tr.doc, tr.doc.content.size - 1))
    }
  }
  // A space before it where it would stick to a word, one after it to write on.
  const { $from } = tr.selection
  const before = $from.parentOffset > 0 ? $from.parent.textBetween($from.parentOffset - 1, $from.parentOffset, undefined, ' ') : ''
  if (before && !/\s/.test(before)) tr = tr.insertText(' ')
  tr = tr.replaceSelectionWith(mention, false).insertText(' ')
  view.dispatch(tr.scrollIntoView())
  view.focus()
}
