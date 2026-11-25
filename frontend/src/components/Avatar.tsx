import { avatarUrl } from '../api/client'
import { avatarPlaceholder } from '../vendor/nexkonten/konten'

/** A picture's stand-in as the account module draws it everywhere (server, iPhone, the operator's list): the first
 * letter of the shown name on a hue from that name; saturation, lightness and the letter's colour from the kit's
 * variables (`--nexui-avatar-*` in `index.css`), so the circle is the same here as in the list. */
// eslint-disable-next-line react-refresh/only-export-components
export function placeholder(shown: string): { letter: string; hue: number; style: { background: string; color: string } } {
  const { letter, hue } = avatarPlaceholder(shown)
  return {
    letter,
    hue,
    style: { background: `hsl(${hue} var(--nexui-avatar-saturation) var(--nexui-avatar-lightness))`, color: 'var(--nexui-avatar-text)' },
  }
}

/** A person as their picture, or a round letter in their colour. */
export function Avatar({ person, size = 32 }: { person: { id: number; name: string; display_name?: string; avatar: string | null }; size?: number }) {
  const shown = person.display_name || person.name
  const url = avatarUrl(person)
  const box = { width: size, height: size }
  if (url) return <img src={url} alt="" title={shown} style={box} className="shrink-0 rounded-full object-cover" />
  const stand = placeholder(shown)
  return (
    <span
      title={shown}
      className="inline-flex shrink-0 items-center justify-center rounded-full font-bold"
      style={{ ...box, fontSize: size * 0.42, ...stand.style }}
      data-avatar="letter"
      data-hue={stand.hue}
    >
      {stand.letter}
    </span>
  )
}
