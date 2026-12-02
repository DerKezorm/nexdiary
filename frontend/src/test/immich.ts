/** The answer of `GET /api/immich` (the shared module immich) for the tests: connected, or switched off for the server. */
import type { ImmichState } from '../vendor/neximmich'

export function immichState(connected: boolean): ImmichState {
  return {
    state: connected ? 'connected' : 'off',
    reason: connected ? null : 'server',
    problem: null,
    missing: [],
    address: connected ? 'https://photos.example.com' : '',
    keys_page: connected ? 'https://photos.example.com/user-settings?isOpen=api-keys' : '',
    needed: ['asset.read', 'asset.view', 'asset.download', 'album.read', 'user.read'],
    optional: [],
    account: connected ? { name: 'Jule', email: 'jule@example.com' } : null,
    version: connected ? '1.140.1' : null,
    since: connected ? '2026-10-01T09:00:00+00:00' : null,
    ok_at: connected ? '2026-10-06T09:00:00+00:00' : null,
    stale_since: null,
    picker: { accepts: ['image'], limit: 20 * 1024 * 1024, forms: ['original'], albums: true, people: false },
  }
}

/** A photo of Immich as the dialog lists it. */
export function immichAsset(id: string, taken_at: string) {
  return { id, kind: 'image' as const, taken_at, duration_ms: null, size: 2_000_000, name: 'IMG_0001.JPG' }
}
