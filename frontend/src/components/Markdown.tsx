/** A page of the diary as elements (`lib/markdown.ts` reads it): never HTML, so nothing written becomes markup. Should
 * reading it ever fail, the page shows the text as it was written, in paragraphs, instead of nothing. */
import { ImageOff } from 'lucide-react'
import { Component, Fragment, useMemo, useState, type CSSProperties, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { photoUrl } from '../api/client'
import { parseBlocks, type Block, type Inline } from '../lib/markdown'
import { cutLayout, isCut, NO_CUT, ratioValue, type TextCut } from '../lib/textPhoto'
import { useLightbox, type ViewerPhoto } from './Lightbox'

/** Where the picture of a photo in the text comes from: the person's own photos, or the route of a shared day. */
export type PhotoSource = (id: string) => string

/** Where a person mentioned in the page leads (V33): the address of the contact, or `null` for the name as text. */
export type MentionLink = (id: string) => string | null

const NO_LINK: MentionLink = () => null

/** Opens the big view at one of the photos of the page. */
type Opener = (index: number, element: HTMLElement) => void

/**
 * A picture inside a page: as wide as the column, as high as its shape says up to a limit (then narrower, never cut
 * further), with its caption. A cut (`lib/textPhoto.ts`) shows that part of the original, turned as it was turned; the
 * original stays whole for the big view a tap opens. A photo that is gone (deleted since) shows a quiet placeholder,
 * never a broken image.
 */
function TextPhoto({ id, caption, cut = NO_CUT, source, onOpen }: { id: string; caption: string; cut?: TextCut; source: PhotoSource; onOpen: (element: HTMLElement) => void }) {
  const { t } = useTranslation()
  const [gone, setGone] = useState(false)
  const [size, setSize] = useState<[number, number] | null>(null)
  const layout = size ? cutLayout(size[0], size[1], cut) : null
  // A cut photo stays out of sight until it can be shown cut: the whole picture never flashes up first.
  const waiting = !layout && isCut(cut)
  const frame = layout ? ({ '--cut-ratio': ratioValue(layout.ratio) } as CSSProperties) : undefined
  return (
    <figure className="diary-photo" data-photo={id}>
      {gone ? (
        <div className="diary-photo-gone" role="img" aria-label={t('textPhoto.gone')}>
          <ImageOff size={18} aria-hidden /> {t('textPhoto.gone')}
        </div>
      ) : (
        <button type="button" className="diary-photo-open" onClick={(event) => onOpen(event.currentTarget)} aria-label={caption || t('photoView.open')}>
          <span className={layout ? 'diary-photo-frame diary-photo-cut' : 'diary-photo-frame'} style={frame}>
            <img
              src={source(id)}
              alt={caption}
              onError={() => setGone(true)}
              onLoad={(event) => setSize([event.currentTarget.naturalWidth, event.currentTarget.naturalHeight])}
              style={layout ? layout.img : waiting ? { visibility: 'hidden' } : undefined}
              draggable={false}
            />
          </span>
        </button>
      )}
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  )
}

/** A person mentioned: a link to the contact where the page knows one, the name as text otherwise. */
function Mention({ id, name, link }: { id: string; name: string; link: MentionLink }) {
  const href = link(id)
  if (!href) return <>{name}</>
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="diary-mention" data-mention={id}>
      {name}
    </a>
  )
}

function renderInline(nodes: Inline[], link: MentionLink): ReactNode[] {
  return nodes.map((node, index) => {
    if (node.kind === 'text') return <Fragment key={index}>{node.text}</Fragment>
    if (node.kind === 'break') return <br key={index} />
    if (node.kind === 'mention') return <Mention key={index} id={node.id} name={node.name} link={link} />
    if (node.kind === 'strong') return <strong key={index}>{renderInline(node.children, link)}</strong>
    return <em key={index}>{renderInline(node.children, link)}</em>
  })
}

function renderBlocks(nodes: Block[], source: PhotoSource, open: Opener, link: MentionLink): ReactNode[] {
  let photo = 0
  return nodes.map((node, index) => {
    switch (node.kind) {
      case 'photo': {
        // Photos stand only at the top of the page: their order there is their place in the big view.
        const at = photo++
        return <TextPhoto key={index} id={node.id} caption={node.caption} cut={node.cut} source={source} onOpen={(element) => open(at, element)} />
      }
      case 'paragraph':
        return <p key={index}>{renderInline(node.children, link)}</p>
      case 'heading':
        return <h2 key={index}>{renderInline(node.children, link)}</h2>
      case 'quote':
        return <blockquote key={index}>{renderBlocks(node.children, source, open, link)}</blockquote>
      case 'list': {
        const items = node.items.map((item, at) => <li key={at}>{renderBlocks(item, source, open, link)}</li>)
        return node.ordered ? (
          <ol key={index} start={node.start === 1 ? undefined : node.start}>
            {items}
          </ol>
        ) : (
          <ul key={index}>{items}</ul>
        )
      }
    }
  })
}

function Read({ text, className, source, link }: { text: string; className: string; source: PhotoSource; link: MentionLink }) {
  const blocks = useMemo(() => parseBlocks(text), [text])
  const { open } = useLightbox()
  // The big view shows the whole original of every photo of the text, the one tapped first.
  const photos = useMemo<ViewerPhoto[]>(
    () => blocks.flatMap((block) => (block.kind === 'photo' ? [{ id: block.id, src: source(block.id), caption: block.caption || undefined, alt: block.caption || undefined }] : [])),
    [blocks, source],
  )
  return <div className={className}>{renderBlocks(blocks, source, (index, element) => open(photos, index, element), link)}</div>
}

const OWN: PhotoSource = (id) => photoUrl(id)

/** The text as it was written, a paragraph per blank line: what shows when reading it failed. */
export function Raw({ text, className }: { text: string; className: string }) {
  return (
    <div className={className}>
      {text.split(/\n\s*\n/).map((part, index) => (
        <p key={index} className="whitespace-pre-line">
          {part}
        </p>
      ))}
    </div>
  )
}

/** Catches a failure while the page is read or drawn and shows the text as written instead. A new text starts afresh
 * (`key`). */
class Guard extends Component<{ text: string; className: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (this.state.failed) return <Raw text={this.props.text} className={this.props.className} />
    return this.props.children
  }
}

/** A page as elements, for `.prose-diary`. A person mentioned is the name as text unless `mention` says where it
 * leads (only the writer's own pages: the contact is in the writer's nexfolk). */
export function Markdown({ text, className = 'prose-diary', photo = OWN, mention = NO_LINK }: { text: string; className?: string; photo?: PhotoSource; mention?: MentionLink }) {
  return (
    <Guard key={text} text={text} className={className}>
      <Read text={text} className={className} source={photo} link={mention} />
    </Guard>
  )
}

