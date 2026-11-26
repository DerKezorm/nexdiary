/**
 * People in an entry (V33): a person from nexfolk mentioned in the page is `[name](nexfolk:<id>)`. The editor keeps it
 * as one piece and writes it back as it came; every other link stays its words. Shown, it leads to the contact in
 * nexfolk only where the page says where (the writer's own page with a connection); without that the name is text.
 */
import { act, createRef } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../i18n'
import { changeLanguage } from '../i18n'
import { Markdown } from '../components/Markdown'
import { parseBlocks, plainText, tame } from '../lib/markdown'
import { contactAddress } from '../lib/mentions'
import { until } from '../test/wait'
import { DiaryEditor, type DiaryEditorHandle } from './DiaryEditor'
import { flatten, type MdNode } from './flatten'

const CONTACT = '3f2a9c1e-7b4d-4e2a-9f00-1c2d3e4f5a6b'
const MENTIONED = `Mit [Mia Muster](nexfolk:${CONTACT}) am See.`
const TEMPLATE = 'https://folk.example.com/?k={id}'

let root: Root
let box: HTMLDivElement

function mount(): void {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
}

beforeAll(async () => {
  await changeLanguage('de')
  const empty = () => ({ x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, toJSON: () => ({}) }) as DOMRect
  Range.prototype.getClientRects ??= (() => []) as unknown as Range['getClientRects']
  Range.prototype.getBoundingClientRect ??= empty
})

afterEach(() => {
  act(() => root?.unmount())
  box?.remove()
})

describe('a mention, read', () => {
  it('is a mention with the id and the name, inside bold too; any other link is its characters', () => {
    expect(parseBlocks(MENTIONED)).toEqual([
      { kind: 'paragraph', children: [{ kind: 'text', text: 'Mit ' }, { kind: 'mention', id: CONTACT, name: 'Mia Muster' }, { kind: 'text', text: ' am See.' }] },
    ])
    expect(parseBlocks(`**[Mia](nexfolk:p1)**`)).toEqual([{ kind: 'paragraph', children: [{ kind: 'strong', children: [{ kind: 'mention', id: 'p1', name: 'Mia' }] }] }])
    for (const text of ['[Mia](https://folk.example.com)', '![Mia](nexfolk:p1)', '[Mia](nexfolk:a b)', '[Mia](nexfolk:p1']) {
      expect(plainText(text), text).toBe(text)
    }
    expect(plainText(MENTIONED)).toBe('Mit Mia Muster am See.')
    expect(plainText('[Mia \\] M](nexfolk:p1)')).toBe('Mia ] M')
  })

  it('stays a mention when the text is written anew for the editor', () => {
    const text = `${'**a** '.repeat(1001)}${MENTIONED}`
    expect(tame(text)).toContain(`[Mia Muster](nexfolk:${CONTACT})`)
  })

  it('leads to the contact in nexfolk where the page says where, else it is the name as text', () => {
    mount()
    act(() => root.render(<Markdown text={MENTIONED} mention={(id) => contactAddress(TEMPLATE, id)} />))
    const link = box.querySelector<HTMLAnchorElement>('a.diary-mention')!
    expect(link.getAttribute('href')).toBe(`https://folk.example.com/?k=${CONTACT}`)
    expect(link.textContent).toBe('Mia Muster')
    expect(link.target).toBe('_blank')
    expect(link.rel).toBe('noopener noreferrer')
    act(() => root.render(<Markdown text={MENTIONED} />))
    expect(box.querySelectorAll('a')).toHaveLength(0)
    expect(box.textContent).toBe('Mit Mia Muster am See.')
  })

  it('never leads anywhere but to a contact at an address of the web', () => {
    expect(contactAddress(TEMPLATE, CONTACT)).toBe(`https://folk.example.com/?k=${CONTACT}`)
    expect(contactAddress(null, CONTACT)).toBeNull()
    expect(contactAddress('javascript:alert(1)//{id}', CONTACT)).toBeNull()
    expect(contactAddress('https://folk.example.com/', CONTACT)).toBeNull()
    expect(contactAddress(TEMPLATE, 'a"b')).toBeNull()
  })
})

describe('a mention in the editor', () => {
  async function show(value: string, handle = createRef<DiaryEditorHandle>()): Promise<HTMLElement> {
    mount()
    await act(async () => {
      root.render(<DiaryEditor ref={handle} value={value} onChange={() => undefined} placeholder="…" label="Text des Tages" />)
    })
    return await until(() => box.querySelector<HTMLElement>('[contenteditable]'), 'the editor starting')
  }

  it('is one piece with the name and comes out as it went in', async () => {
    const handle = createRef<DiaryEditorHandle>()
    const editable = await show(MENTIONED, handle)
    expect(editable.querySelector(`.diary-mention[data-mention="${CONTACT}"]`)!.textContent).toBe('Mia Muster')
    expect(editable.querySelectorAll('a, [href]')).toHaveLength(0)
    expect(handle.current!.getMarkdown()).toBe(MENTIONED)
  })

  it('goes in where nobody wrote yet at the end, with a space before it', async () => {
    const handle = createRef<DiaryEditorHandle>()
    await show('Ein Tag am See', handle)
    act(() => handle.current!.insertMention(CONTACT, ' Mia   Muster '))
    expect(handle.current!.getMarkdown()).toBe(`Ein Tag am See [Mia Muster](nexfolk:${CONTACT})`)
    act(() => handle.current!.insertMention('a b)', 'Lou'))
    expect(handle.current!.getMarkdown(), 'an id a mention cannot hold puts nothing in').toBe(`Ein Tag am See [Mia Muster](nexfolk:${CONTACT})`)
  })

  it('keeps only plain words and the address of a contact; every other link is its words', () => {
    const tree = (children: MdNode[]): MdNode => ({ type: 'root', children: [{ type: 'paragraph', children }] })
    const link = (url: string, children: MdNode[]): MdNode => ({ type: 'link', url, children })
    const words = (value: string): MdNode => ({ type: 'text', value })
    expect(flatten(tree([link(`nexfolk:${CONTACT}`, [words('Mia Muster')])])).children![0].children).toEqual([{ type: 'diaryMention', id: CONTACT, name: 'Mia Muster' }])
    for (const other of [link('https://folk.example.com/?k=1', [words('Mia')]), link('nexfolk:a b', [words('Mia')]), link('nexfolk:p1', [{ type: 'strong', children: [words('Mia')] }])]) {
      const out = flatten(tree([other])).children![0].children!
      expect(out.some((node) => node.type === 'diaryMention'), String(other.url)).toBe(false)
    }
  })
})
