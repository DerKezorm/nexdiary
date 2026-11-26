/** nexdiary's side of the operator's account list of the shared account module (konten 1.1.0): what its server can do
 * (the module's standard functions and nexdiary's features: a storage limit per account, "KI erlaubt", "Immich
 * erlaubt", deleting with 30 days to bring back), and its rows as the module knows them. */
import { avatarUrl, type AccountRow } from '../../api/client'
import { accountActions, capsOf, type AccountAction, type AccountCaps, type ListedAccount } from '../../vendor/nexkonten/konten'

/** What nexdiary's server can do for the operator: everything of the module (konten 1.1.0, `capsOf`). */
export const APP_CAPS: AccountCaps = capsOf('nexdiary', {
  rename: true,
  emailRemove: true,
  resetLink: true,
  factorReset: true,
  signOut: true,
  unlink: true,
})

/** The module's rights (`ai`, `immich`) and nexdiary's fields for them (`PUT /api/accounts/{id}/permissions`). */
export const PERMISSIONS = { ai: 'ai_allowed', immich: 'immich_allowed' } as const
export type Permission = (typeof PERMISSIONS)[keyof typeof PERMISSIONS]

/** The buttons and boxes of the dialog "Manage" for one account, in the module's order (``NOT_ON_SELF`` of the module
 * keeps role, block, delete, links, factor reset, sign out everywhere and unlinking off the own account). */
export function manageActions(listed: ListedAccount): AccountAction[] {
  return accountActions(listed, APP_CAPS)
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
    deletedAt: row.deleted_at ?? null,
    purgeAt: row.purge_at ?? null,
    lastSeenAt: row.last_seen_at ?? null,
    picture: avatarUrl(row),
    storageLimit: row.storage_limit ?? null,
    storageUsed: row.storage_used ?? 0,
    rights: [...(row.ai_allowed !== false ? ['ai'] : []), ...(row.immich_allowed !== false ? ['immich'] : [])],
  }
}
