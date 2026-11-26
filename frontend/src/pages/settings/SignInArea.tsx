/**
 * Server › Sign-in (plan "Einstellungen", Anmeldung), the whole page from the shared modules: konten's `SignInPage`
 * (the emergency hammer's notice, "Bereit fürs Internet?" with nexdiary's own points "Einträge verschlüsselt" and
 * "Hauptschlüssel gesichert", the card "Anmeldung") with the module oidc's `SignInProviders` after it
 * ("Anmeldeanbieter", "authentik in einem Schritt"). nexdiary hands over its words, its server's answers and how it
 * calls it; order, wording, kinds and sizes come from the modules.
 *
 * The switches go to `/api/server/sign-in` (the module's rules: the password sign-in off only with an active provider,
 * the second factor for everybody on only with an own one, off only with the password); the public address keeps its
 * own way (`PUT /api/settings`, the question when authentik knows the old one). Which points of "Bereit fürs
 * Internet?" are open stays per device.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api, ApiError, oidcAdminApi } from '../../api/client'
import { problemText } from '../../lib/errors'
import { useAuth } from '../../state/auth'
import type { Readiness } from '../../vendor/nexkonten/konten'
import { SignInPage, type AddressQuestion, type SignInChange, type SignInView } from '../../vendor/nexkonten/SignInPage'
import { SignInProviders, type ErrorOf, type OidcAdminCalls, type OidcProviderForm } from '../../vendor/nexoidc/SignInProviders'

const APP = 'nexdiary'
const FOLDS = 'nexdiary.fold.ready'

type View = SignInView & { public_url: string }

/** How the provider cards call nexdiary's routes (the module oidc's under `/api`). */
const CALLS: OidcAdminCalls = {
  providers: () => oidcAdminApi.providers() as never,
  add: (form: OidcProviderForm) => oidcAdminApi.addProvider(form as never),
  save: (id, form: OidcProviderForm) => oidcAdminApi.saveProvider(Number(id), form as never),
  remove: (id) => oidcAdminApi.removeProvider(Number(id)),
  impact: (id, issuer) => oidcAdminApi.providerImpact(Number(id), issuer ?? '') as never,
  order: (ids) => oidcAdminApi.orderProviders(ids.map(Number)),
  authentik: (url, token, confirm, publicUrl) => oidcAdminApi.authentik(url, token, confirm, publicUrl) as never,
  authentikAddress: () => oidcAdminApi.authentikAddress() as never,
  authentikSaveAddress: (publicUrl, confirm) => oidcAdminApi.authentikSaveAddress(publicUrl, confirm) as never,
}

/** A refusal as the module oidc reads it: the server's code and the values of the answer. */
// eslint-disable-next-line react-refresh/only-export-components
export const errorOf: ErrorOf = (error) => (error instanceof ApiError ? { code: error.code, values: error.values } : null)

function storedFolds(): Record<string, boolean> {
  try {
    const value = JSON.parse(localStorage.getItem(FOLDS) ?? '{}') as unknown
    return value && typeof value === 'object' ? (value as Record<string, boolean>) : {}
  } catch {
    return {}
  }
}

export function SignInArea() {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [view, setView] = useState<View | null>(null)
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [opened, setOpened] = useState<Record<string, boolean>>(storedFolds)
  const load = useCallback(async () => {
    const [found, ready] = await Promise.all([
      api<View>('/api/server/sign-in'),
      api<Readiness>('/api/server/readiness').catch(() => null),
    ])
    setView(found)
    setReadiness(ready)
  }, [])
  useEffect(() => {
    void load().catch(() => undefined)
  }, [load])
  const translate = useMemo(() => (key: string, values?: Record<string, unknown>) => t(key, values), [t])
  if (!view) return null

  const saveAddress = async (url: string, confirm: boolean): Promise<AddressQuestion | null> => {
    try {
      await api('/api/settings', { method: 'PUT', body: { public_url: url, confirm_address: confirm } })
    } catch (error) {
      if (error instanceof ApiError && error.code === 'public_url_change') {
        return { count: Number(error.values.count ?? 0), hand: Number(error.values.hand ?? 0), address: String(error.values.address ?? '') }
      }
      throw error
    }
    await load()
    return null
  }

  return (
    <SignInPage
      t={translate}
      app={APP}
      view={view}
      readiness={readiness}
      publicUrl={view.public_url}
      operatorHasPassword={me?.sign_in === 'password'}
      onChange={async (change: SignInChange, password?: string) => {
        setView(await api<View>('/api/server/sign-in', { method: 'PUT', body: { ...change, current_password: password ?? '' } }))
        setReadiness(await api<Readiness>('/api/server/readiness').catch(() => null))
      }}
      onSaveAddress={saveAddress}
      errorText={problemText}
      saved={t('settings.saved')}
      open={opened}
      onOpenChange={(key, open) => {
        const next = { ...opened, [key]: open }
        setOpened(next)
        try {
          localStorage.setItem(FOLDS, JSON.stringify(next))
        } catch {
          // Without storage the points start closed again next time.
        }
      }}
      providers={<SignInProviders t={translate} app={APP} apiPrefix="/api" calls={CALLS} errorOf={errorOf} publicUrl={view.public_url} onAddress={load} />}
    />
  )
}
