/**
 * The areas of the settings, as in nexnotes, each with its own address (`/einstellungen/<slug>`): "My account" for
 * every account, "Server" for the operator only, and "About nexdiary" (`/einstellungen/ueber`) for everyone at the end
 * of the navigation, outside the groups. `/einstellungen` is the profile. The addresses of before (`/konto?tab=…`,
 * `/einstellungen?tab=…`, `/ueber`) lead to the area that holds their cards now.
 */
import {
  Bell,
  BellRing,
  HardDrive,
  Image,
  Info,
  KeyRound,
  Mail,
  Palette,
  PenLine,
  Plug,
  ScrollText,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  Users,
  type LucideIcon,
} from 'lucide-react'

import type { Me } from '../../api/client'

type Role = Me['role']

export type AccountSlug = 'profil' | 'sicherheit' | 'darstellung' | 'schreiben' | 'erinnerungen' | 'ki' | 'verbindungen'
export type ServerSlug = 'allgemein' | 'anmeldung' | 'mail' | 'speicher' | 'ki-anbieter' | 'immich' | 'web-push' | 'konten' | 'log'
export type AreaSlug = AccountSlug | ServerSlug | 'ueber'
export type AreaGroup = 'account' | 'server'

export type Area = { slug: AreaSlug; group: AreaGroup; icon: LucideIcon; key: string }

/**
 * In the order of the navigation; `key` names the texts `settings.areas.<key>.title` and `.text`. Where an area is
 * also in nexnotes it has its name, icon and place; the areas only nexdiary has stand after them in their group.
 */
export const AREAS: Area[] = [
  { slug: 'profil', group: 'account', icon: UserRound, key: 'profile' },
  { slug: 'sicherheit', group: 'account', icon: ShieldCheck, key: 'security' },
  { slug: 'darstellung', group: 'account', icon: Palette, key: 'appearance' },
  { slug: 'schreiben', group: 'account', icon: PenLine, key: 'writing' },
  { slug: 'erinnerungen', group: 'account', icon: Bell, key: 'reminders' },
  { slug: 'ki', group: 'account', icon: Sparkles, key: 'ai' },
  { slug: 'verbindungen', group: 'account', icon: Plug, key: 'connections' },
  { slug: 'allgemein', group: 'server', icon: SlidersHorizontal, key: 'general' },
  { slug: 'anmeldung', group: 'server', icon: KeyRound, key: 'signIn' },
  { slug: 'mail', group: 'server', icon: Mail, key: 'mail' },
  { slug: 'speicher', group: 'server', icon: HardDrive, key: 'storage' },
  { slug: 'ki-anbieter', group: 'server', icon: Sparkles, key: 'aiServer' },
  { slug: 'immich', group: 'server', icon: Image, key: 'immich' },
  { slug: 'web-push', group: 'server', icon: BellRing, key: 'push' },
  { slug: 'konten', group: 'server', icon: Users, key: 'accounts' },
  { slug: 'log', group: 'server', icon: ScrollText, key: 'log' },
]

export const GROUPS: AreaGroup[] = ['account', 'server']

/** "About nexdiary": an area of every account, below the groups (its `group` only says who may open it). */
export const ABOUT_AREA: Area = { slug: 'ueber', group: 'account', icon: Info, key: 'about' }

export function findArea(slug: AreaSlug): Area | undefined {
  return slug === ABOUT_AREA.slug ? ABOUT_AREA : AREAS.find((area) => area.slug === slug)
}

/** The areas an account may open: the operator all, a member those of its own account. */
export function areasFor(role: Role | undefined): Area[] {
  return role === 'operator' ? AREAS : AREAS.filter((area) => area.group === 'account')
}

export function areaPath(slug: AreaSlug): string {
  return `/einstellungen/${slug}`
}

/** The tabs of "My account" before (`/konto?tab=…`). */
const FORMER_ACCOUNT: Record<string, AreaSlug> = {
  profile: 'profil',
  security: 'sicherheit',
  looks: 'darstellung',
  writing: 'schreiben',
  reminders: 'erinnerungen',
  ai: 'ki',
  connections: 'verbindungen',
}

/** The tabs of the settings before (`/einstellungen?tab=…`, and `?tab=server&sub=…` before that). */
const FORMER_SETTINGS: Record<string, AreaSlug> = {
  accounts: 'konten',
  signin: 'anmeldung',
  mail: 'mail',
  ai: 'ki-anbieter',
  immich: 'immich',
  push: 'web-push',
  files: 'allgemein',
  backups: 'speicher',
  languages: 'allgemein',
  log: 'log',
  api: 'konten',
  looks: 'darstellung',
  general: 'schreiben',
}

/** Keeps the answer of a provider after linking (`?linked=`, `?error=`): it belongs to Security. */
function providerAnswer(params: URLSearchParams): string {
  const kept = new URLSearchParams()
  for (const name of ['linked', 'error']) {
    const value = params.get(name)
    if (value !== null) kept.set(name, value)
  }
  const text = kept.toString()
  return text ? `?${text}` : ''
}

/**
 * Where `/konto` leads now. The server still sends people there (the notice of a new sign-in, the way back from a
 * provider), so the address stays a way in.
 */
export function formerAccountAddress(search: string): string {
  const params = new URLSearchParams(search)
  const answer = providerAnswer(params)
  if (answer) return areaPath('sicherheit') + answer
  return areaPath(FORMER_ACCOUNT[params.get('tab') ?? ''] ?? 'profil')
}

/**
 * Where an address of the settings leads: the area itself, or the address to go to instead (an address of before, an
 * area the account may not open, which goes to the profile).
 */
export function resolveArea(asked: string | undefined, role: Role | undefined, search: string): { area: AreaSlug } | { redirect: string } {
  const allowed = areasFor(role)
  if (asked === undefined) {
    const params = new URLSearchParams(search)
    const answer = providerAnswer(params)
    if (answer) return { redirect: areaPath('sicherheit') + answer }
    const tab = params.get('tab') === 'server' ? params.get('sub') : params.get('tab')
    const former = tab ? FORMER_SETTINGS[tab] : undefined
    if (former && allowed.some((area) => area.slug === former)) return { redirect: areaPath(former) }
    // An old tab that is gone, or one the account may not open: the profile, with a clean address.
    if (params.has('tab')) return { redirect: areaPath('profil') }
    return { area: 'profil' }
  }
  if (asked === ABOUT_AREA.slug || allowed.some((area) => area.slug === asked)) return { area: asked as AreaSlug }
  return { redirect: areaPath('profil') }
}
