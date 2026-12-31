/** The ways to a sign-in provider (the shared sign-in module's start route, `vendor/nexoidc`): where its button leads,
 * and the fresh sign-in an account without a password needs before a change the server refused (`sign_in_again`). */
import type { FreshSignIn } from '../vendor/nexkonten/SecurityBoxes'

/** Where a provider's button leads: its start, with the invitation when one is accepted, or the page a direct link
 * asked for (the server keeps it beside the attempt and lands there, through its code step too). `fresh`: the provider
 * asks for the sign-in again instead of passing its running session through. */
export function startAddress(slug: string, { invite, next, fresh = false }: { invite?: string; next?: string; fresh?: boolean } = {}): string {
  const start = `/api/oidc/${encodeURIComponent(slug)}/start`
  if (invite) return `${start}?invite=${encodeURIComponent(invite)}`
  const query = [next && next !== '/' ? `next=${encodeURIComponent(next)}` : '', fresh ? 'fresh=1' : ''].filter(Boolean).join('&')
  return query ? `${start}?${query}` : start
}

/** Off to the provider (a full page load: the way back comes to the server, not to this page). */
export function go(url: string): void {
  window.location.assign(url)
}

/** This page, to come back to; without what an earlier way back from a provider left in its address. */
function here(): string {
  const { pathname, search } = window.location
  const query = new URLSearchParams(search)
  query.delete('linked')
  query.delete('error')
  const rest = query.toString()
  return rest ? `${pathname}?${rest}` : pathname
}

/** The providers a refusal names for a fresh sign-in, each with its way there and back to this page (`to`); nothing for
 * every other refusal. */
export function signInAgain(error: unknown, t: (key: string, values?: Record<string, unknown>) => string, to: (url: string) => void = go): FreshSignIn[] {
  const { code, values } = (error ?? {}) as { code?: unknown; values?: { providers?: unknown } }
  if (code !== 'sign_in_again' || !Array.isArray(values?.providers)) return []
  return (values.providers as { slug: string; label: string }[]).map(({ slug, label }) => ({
    key: slug,
    label: t('oidc.login.button', { name: label }),
    go: () => to(startAddress(slug, { next: here(), fresh: true })),
  }))
}
