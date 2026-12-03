/**
 * The iPhone and iPad app (the shared module geraete, since schema 19): the card "Geräte" under My account ›
 * Connections (place 1), the kinds of notification per device under My account › Notifications, and the page
 * `/app-connect` the app opens in the system's sign-in sheet. The operator's part for one account stands in the
 * dialog "Verwalten" of Server › Accounts (`AccountsTab.tsx`).
 */
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'

import { Wordmark } from '../../components/Logo'
import { ThemeSwitcher } from '../../components/ThemeSwitcher'
import { useAuth } from '../../state/auth'
import { AppConnectPage, DevicePushCard, DevicesCard } from '../../vendor/nexgeraete'
import { CONNECTIONS, DEVICES_BASE, SERVER_CONNECTIONS, deviceRequest } from './deviceRequest'

/** My account › Connections, place 1: every paired iPhone, iPad and Mac, and "iPhone oder iPad verbinden". */
export function ConnectionDevices() {
  const { i18n } = useTranslation()
  const { me } = useAuth()
  return (
    <DevicesCard
      request={deviceRequest}
      base={DEVICES_BASE}
      app="nexdiary"
      language={i18n.language}
      operator={me?.role === 'operator'}
      serverHref={SERVER_CONNECTIONS}
    />
  )
}

/** My account › Notifications, after "Auf welchem Weg": what each device hears (shared days, the family question,
 * time capsules). */
export function DevicesPush() {
  const { i18n } = useTranslation()
  return <DevicePushCard request={deviceRequest} base={DEVICES_BASE} app="nexdiary" language={i18n.language} connectionsHref={CONNECTIONS} />
}

function frame(card: ReactNode): ReactNode {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex items-center justify-between px-5 py-4">
        <Wordmark size={32} />
        <ThemeSwitcher />
      </header>
      <main className="flex flex-1 items-start justify-center px-4 pt-[6vh] pb-10">{card}</main>
    </div>
  )
}

/** `/app-connect`: behind nexdiary's sign-in (`SignedIn` in `App.tsx` leads to it and back), the module asks
 * "nexdiary-App mit deinem Konto verbinden?". Nothing happens without the click. */
export function AppConnectRoute() {
  const { i18n } = useTranslation()
  const { me } = useAuth()
  const location = useLocation()
  return (
    <AppConnectPage
      request={deviceRequest}
      base={DEVICES_BASE}
      app="nexdiary"
      scheme="nexdiary"
      account={me ? { name: me.display_name || me.name, login: me.name } : null}
      language={i18n.language}
      search={location.search}
      frame={frame}
    />
  )
}
