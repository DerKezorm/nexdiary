/**
 * The areas of the settings, each with its own address (`/settings/<slug>`, plan "Einstellungen"): "Mein Konto" for
 * every account (Profile, Security, Appearance, then nexdiary's own Writing and AI, Notifications, Connections),
 * "Server" for the operator only (General, Connections, Sign-in, Mail, Storage and backups, then nexdiary's own AI
 * provider, Accounts, Log), and "Über nexdiary" (`/settings/about`) for everyone, set apart at the end. Titles and lines
 * of the shared areas come from the ui kit (`areaText`); nexdiary's own keep theirs (`settings.areas.<key>`).
 *
 * The addresses of before lead on, for good: `/einstellungen/<deutscher slug>` (every area of 0.12.0, "Web Push" now a
 * card under General, "Erinnerungen" now Notifications), `/einstellungen?tab=…` and `?tab=server&sub=…` of the tabs
 * before, `/konto?tab=…`, `/ueber`.
 *
 * Server › Connections (`server-connections`, plan E67, ui 1.2.1) holds "Andere nex-Apps" and "Schnittstellen", which
 * stood under General before: `/settings/general#nex-apps` and `#interfaces` lead there with their anchor. Since 0.15.0
 * also "Immich" (the shared module immich): the area Server › Immich of before (`/settings/immich`,
 * `/einstellungen/immich`, `?tab=immich`) leads to its card there (`#immich`).
 */
import { PenLine } from 'lucide-react'

import type { IconLike } from '../../vendor/nexui'
import type { Me } from '../../api/client'

type Role = Me['role']

export type AccountSlug = 'profile' | 'security' | 'appearance' | 'writing' | 'ai' | 'notifications' | 'connections'
export type ServerSlug = 'general' | 'server-connections' | 'sign-in' | 'mail' | 'storage' | 'ai-provider' | 'accounts' | 'log'
export type AreaSlug = AccountSlug | ServerSlug | 'about'
export type AreaGroup = 'account' | 'server'

/** `own`: an area of nexdiary alone, its title and line under `settings.areas.<key>`; `key` names them. The kit has
 * only the title of "KI-Anbieter" (`ai-provider`), so its line is nexdiary's too. */
export type Area = { slug: AreaSlug; group: AreaGroup; icon: IconLike; own?: boolean; key?: string }

/** In the order of the navigation (plan "Einstellungen", "Reihenfolge Mein Konto" and "Reihenfolge Server"). */
export const AREAS: Area[] = [
  { slug: 'profile', group: 'account', icon: 'UserRound' },
  { slug: 'security', group: 'account', icon: 'ShieldCheck' },
  { slug: 'appearance', group: 'account', icon: 'Palette' },
  { slug: 'writing', group: 'account', icon: PenLine, own: true, key: 'writing' },
  { slug: 'ai', group: 'account', icon: 'Sparkles', own: true, key: 'ai' },
  { slug: 'notifications', group: 'account', icon: 'Bell' },
  { slug: 'connections', group: 'account', icon: 'Plug' },
  { slug: 'general', group: 'server', icon: 'SlidersHorizontal' },
  { slug: 'server-connections', group: 'server', icon: 'Plug' },
  { slug: 'sign-in', group: 'server', icon: 'KeyRound' },
  { slug: 'mail', group: 'server', icon: 'Mail' },
  { slug: 'storage', group: 'server', icon: 'HardDrive' },
  { slug: 'ai-provider', group: 'server', icon: 'Sparkles', key: 'aiServer' },
  { slug: 'accounts', group: 'server', icon: 'Users' },
  { slug: 'log', group: 'server', icon: 'ScrollText' },
]

export const GROUPS: AreaGroup[] = ['account', 'server']

/** "Über nexdiary": an area of every account, below the groups (its `group` only says who may open it). */
export const ABOUT_AREA: Area = { slug: 'about', group: 'account', icon: 'Info' }

export function findArea(slug: AreaSlug): Area | undefined {
  return slug === ABOUT_AREA.slug ? ABOUT_AREA : AREAS.find((area) => area.slug === slug)
}

/** The cards that left Server › General for Server › Connections (E67), by their anchor. */
const MOVED_FROM_GENERAL = new Set(['#nex-apps', '#interfaces'])
/** The area Server › Immich of before (0.12.0 to 0.14.0): its card stands under Server › Connections since 0.15.0. */
const IMMICH_BEFORE = 'immich'

/** The areas an account may open: the operator all, a member those of its own account. */
export function areasFor(role: Role | undefined): Area[] {
  return role === 'operator' ? AREAS : AREAS.filter((area) => area.group === 'account')
}

export function areaPath(slug: AreaSlug): string {
  return `/settings/${slug}`
}

/** The German slugs of 0.12.0 (`/einstellungen/<slug>`) and where each leads now; "Web Push" is a card under General. */
export const FORMER_SLUGS: Record<string, AreaSlug> = {
  profil: 'profile',
  sicherheit: 'security',
  darstellung: 'appearance',
  schreiben: 'writing',
  erinnerungen: 'notifications',
  ki: 'ai',
  verbindungen: 'connections',
  allgemein: 'general',
  anmeldung: 'sign-in',
  mail: 'mail',
  speicher: 'storage',
  'ki-anbieter': 'ai-provider',
  immich: 'server-connections',
  'web-push': 'general',
  konten: 'accounts',
  log: 'log',
  ueber: 'about',
}

/** The tabs of "My account" before (`/konto?tab=…`). */
const FORMER_ACCOUNT: Record<string, AreaSlug> = {
  profile: 'profile',
  security: 'security',
  looks: 'appearance',
  writing: 'writing',
  reminders: 'notifications',
  ai: 'ai',
  connections: 'connections',
}

/** The tabs of the settings before (`/einstellungen?tab=…`, and `?tab=server&sub=…` before that). */
const FORMER_SETTINGS: Record<string, AreaSlug> = {
  accounts: 'accounts',
  signin: 'sign-in',
  mail: 'mail',
  ai: 'ai-provider',
  immich: 'server-connections',
  push: 'general',
  files: 'general',
  backups: 'storage',
  languages: 'general',
  log: 'log',
  api: 'accounts',
  looks: 'appearance',
  general: 'writing',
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
 * Where `/konto` leads now. The server sent people there before (the notice of a new sign-in, the way back from a
 * provider), so the address stays a way in.
 */
export function formerAccountAddress(search: string): string {
  const params = new URLSearchParams(search)
  const answer = providerAnswer(params)
  if (answer) return areaPath('security') + answer
  return areaPath(FORMER_ACCOUNT[params.get('tab') ?? ''] ?? 'profile')
}

/**
 * Where an address of `/einstellungen` (0.12.0) leads: `/einstellungen/<slug>` to its area, `/einstellungen` with the
 * tabs of before to theirs, the answer of a provider to Security; the rest of the address (a provider's answer) stays.
 */
export function formerSettingsAddress(slug: string | undefined, search: string): string {
  const params = new URLSearchParams(search)
  const answer = providerAnswer(params)
  if (slug !== undefined) return areaPath(FORMER_SLUGS[slug] ?? 'profile') + answer
  if (answer) return areaPath('security') + answer
  const tab = params.get('tab') === 'server' ? params.get('sub') : params.get('tab')
  const former = tab ? FORMER_SETTINGS[tab] : undefined
  return former ? areaPath(former) : '/settings'
}

/**
 * Where an address of the settings leads: the area itself, or the address to go to instead (an area the account may
 * not open, which goes to the settings' start). `/settings` alone shows the profile (and on a phone the list). The
 * answer of a provider after linking (`?linked=`, `?error=`) belongs to Security, where the providers are. A link to a
 * card that moved to Server › Connections (E67) lands at its new place, its anchor kept.
 */
export function resolveArea(asked: string | undefined, role: Role | undefined, search: string, hash = ''): { area: AreaSlug } | { redirect: string } {
  const allowed = areasFor(role)
  // E67: the cards' "Einrichten" of before, a partner's link and saved links to General with the anchor of a moved card.
  if (asked === 'general' && MOVED_FROM_GENERAL.has(hash) && allowed.some((area) => area.slug === 'server-connections')) {
    return { redirect: areaPath('server-connections') + search + hash }
  }
  if (asked === IMMICH_BEFORE && allowed.some((area) => area.slug === 'server-connections')) {
    return { redirect: `${areaPath('server-connections')}${search}#immich` }
  }
  if (asked === undefined) {
    const answer = providerAnswer(new URLSearchParams(search))
    if (answer) return { redirect: areaPath('security') + answer }
    return { area: 'profile' }
  }
  if (asked === ABOUT_AREA.slug || allowed.some((area) => area.slug === asked)) return { area: asked as AreaSlug }
  // A German slug of before under the new address, too.
  const former = FORMER_SLUGS[asked]
  if (former && (former === ABOUT_AREA.slug || allowed.some((area) => area.slug === former))) return { redirect: areaPath(former) }
  return { redirect: '/settings' }
}
