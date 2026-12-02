/**
 * nexdiary's side of the shared module immich (`vendor/neximmich`, since 0.15.0) in the page: its client for the
 * module's routes (`/api/immich`), what the page knows of the account's connection (`useImmich`, asked once per account
 * and kept up to date by the card under Mein Konto › Verbindungen), and taking the chosen photos for a day, a note or
 * the text (`takeFromImmich`). "Aus Immich" shows only while the connection says `connected`.
 */
import { useEffect, useSyncExternalStore } from 'react'

import { api, ApiError, immichApi, type ImmichTarget, type Photo } from '../api/client'
import { useAuth } from '../state/auth'
import { IMMICH_BASE, type ImmichAsset, type ImmichRequest, type ImmichState } from '../vendor/neximmich'

export const immichRequest: ImmichRequest = <T,>(path: string, init: Parameters<ImmichRequest>[1] = {}) =>
  api<T>(path, { method: init.method, body: init.body, query: init.query })

let known: ImmichState | null = null
let owner: number | null = null
let asking: Promise<void> | null = null
const listeners = new Set<() => void>()

function publish(): void {
  for (const listener of listeners) listener()
}

/** The connection as the server says it now (and everybody who shows "Aus Immich" hears it). */
export function keepImmich(state: ImmichState | null): void {
  known = state
  publish()
}

/** Asks the server once per account (again with `fresh`); a refusal leaves "Aus Immich" away. */
export function loadImmich(fresh = false): Promise<void> {
  if (asking && !fresh) return asking
  const asked = owner
  asking = immichRequest<ImmichState>(IMMICH_BASE).then(
    (state) => void (owner === asked && keepImmich(state)),
    () => void (owner === asked && keepImmich(null)),
  )
  return asking
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** The account's connection, or null while it is not known (or Immich is not there for it). */
export function useImmich(): ImmichState | null {
  const { me } = useAuth()
  const id = me?.id ?? null
  useEffect(() => {
    if (id === owner && (asking || id === null)) return
    owner = id
    asking = null
    keepImmich(null)
    if (id !== null) void loadImmich()
  }, [id])
  return useSyncExternalStore(subscribe, () => (owner === id ? known : null))
}

/** Whether "Aus Immich" may be offered: null while that is being asked, then whether the account's Immich is
 * connected. */
export function useImmichReady(): boolean | null {
  const state = useImmich()
  return state === null ? null : state.state === 'connected'
}

/** Forgets what the page knew (another account, the tests). */
export function forgetImmich(): void {
  known = null
  owner = null
  asking = null
  publish()
}

/** A photo the server refused, and why (its code and values). */
export type ImmichRefusal = { asset: ImmichAsset; code: string; values: Record<string, unknown> }

/**
 * The chosen photos for the day, one after the other: the server fetches each from Immich and keeps it the way of an
 * upload. What came, in the order chosen; what was refused, with its reason.
 */
export async function takeFromImmich(assets: ImmichAsset[], target: ImmichTarget): Promise<{ taken: Photo[]; refused: ImmichRefusal[] }> {
  const taken: Photo[] = []
  const refused: ImmichRefusal[] = []
  for (const asset of assets) {
    try {
      taken.push(await immichApi.take(asset.id, target))
    } catch (error) {
      refused.push({ asset, code: error instanceof ApiError ? error.code : 'internal_error', values: error instanceof ApiError ? error.values : {} })
    }
  }
  return { taken, refused }
}
