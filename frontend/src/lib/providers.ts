/** The way to a sign-in provider (the shared sign-in module's start route, `vendor/nexoidc`). */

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
