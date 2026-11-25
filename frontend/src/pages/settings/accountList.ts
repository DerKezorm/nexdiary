/** nexdiary's side of the operator's account list of the shared account module (konten 0.3.9): what its server can do,
 * its own boxes in the dialog "Manage", and its rows as the module knows them. */
import { avatarUrl, type AccountRow } from '../../api/client'
import { accountActions, type AccountAction, type AccountCaps, type ListedAccount, type OwnAction } from '../../vendor/nexkonten/konten'

/** What nexdiary's server can do for the operator (konten 0.3.9, `ACCOUNT_CAPS`): everything of the module but bringing
 * a deleted account back (nexdiary deletes for good, with every page and photo). */
export const APP_CAPS: AccountCaps = {
  rename: true,
  roles: true,
  emailRemove: true,
  resetLink: true,
  factorReset: true,
  signOut: true,
  unlink: true,
  blocking: true,
  remove: true,
  restore: false,
}

/** nexdiary's own rights of an account, as boxes in the group "Rights" (`OwnCheck`), saved at once without a question
 * (`PUT /api/accounts/{id}/permissions`), on the operator's own account too: the AI and Immich. */
export const PERMISSIONS = ['ai_allowed', 'immich_allowed'] as const
export type Permission = (typeof PERMISSIONS)[number]

const PERMISSION_LABELS: Record<Permission, string> = { ai_allowed: 'server.aiAllowed', immich_allowed: 'server.immichAllowed' }

/** The boxes of one account, ticked as it stands. */
export function ownActions(row: Pick<AccountRow, Permission>): OwnAction[] {
  return PERMISSIONS.map((name) => ({ name, label: PERMISSION_LABELS[name], group: 'rights', checked: Boolean(row[name]) }))
}

/** The module's buttons nexdiary does not offer on the operator's own account, though konten 0.3.9 still shows them
 * there ("Beim Bauen entschieden"): signing oneself out everywhere ("Sign out everywhere else" under Security is that)
 * and taking one's own provider link (under Security too). */
const NOT_ON_OWN = new Set(['account.signOutAccount', 'account.unlinkProvider'])

/** The buttons and boxes of the dialog "Manage" for one account, in the module's order. */
export function manageActions(row: AccountRow, listed: ListedAccount): AccountAction[] {
  return accountActions(listed, APP_CAPS, ownActions(row)).filter((action) => !(listed.self && NOT_ON_OWN.has(action.name.split(':')[0] ?? '')))
}

/** One row of nexdiary's answer as the module's list knows it (the names of the interface stay). */
export function listedOf(row: AccountRow, ownId: number | undefined): ListedAccount {
  return {
    id: row.id,
    username: row.name,
    displayName: row.display_name ?? '',
    email: row.email ?? '',
    emailConfirmed: row.email ? Boolean(row.email_confirmed) : undefined,
    emailDuplicate: Boolean(row.email_duplicate),
    operator: row.role === 'operator',
    self: row.self ?? row.id === ownId,
    hasPassword: row.has_password ?? row.sign_in === 'password',
    authenticator: Boolean(row.totp),
    passkeys: row.passkeys ?? 0,
    providers: (row.providers ?? []).map((provider) => ({ id: provider.id, label: provider.label })),
    blocked: Boolean(row.blocked),
    blockedAt: row.blocked_at ?? null,
    locked: Boolean(row.locked),
    lastSeenAt: row.last_seen_at ?? null,
    picture: avatarUrl(row),
  }
}
