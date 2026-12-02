/**
 * What each area of the settings shows, in the order of the plan "Einstellungen": only cards. The cards stay in their
 * files; an area only picks them.
 */
import { useTranslation } from 'react-i18next'

import { useAuth } from '../../state/auth'
import { AboutArea } from '../AboutPage'
import { AccountArea } from '../AccountPage'
import { AccountsTab } from './AccountsTab'
import { AppearanceArea } from './AppearanceArea'
import type { AreaSlug } from './areas'
import { AttachmentsCard } from './AttachmentsCard'
import { ConnectionsArea } from './ConnectionsArea'
import { ImmichServerCard } from '../../immich/Cards'
import { AllKeys, Interfaces } from './KeysCards'
import { AiProviderSettings } from './KiAreas'
import { OtherAppsOperator } from './VerbindenParts'
import { LogCard } from './LogArea'
import { NotificationsArea } from './NotificationsArea'
import { PushServerCard } from './PushCards'
import { EncryptionCard } from './ReadinessCards'
import { LanguagesArea } from './LanguagesArea'
import { MailArea, useServerSettings, WhatYouSee } from './ServerCards'
import { SignInArea } from './SignInArea'
import { StorageArea } from './StorageArea'

export function AreaContent({ area }: { area: AreaSlug }) {
  const { t } = useTranslation()
  const { me } = useAuth()
  if (!me) return null
  switch (area) {
    case 'profile':
    case 'security':
    case 'writing':
    case 'ai':
      return <AccountArea part={area} />
    case 'appearance':
      return <AppearanceArea />
    case 'notifications':
      return <NotificationsArea me={me} />
    case 'connections':
      return <ConnectionsArea />
    case 'general':
      return (
        <>
          <AttachmentsCard />
          <PushServerCard />
          <LanguagesArea />
        </>
      )
    case 'server-connections':
      // E67: the operator's mirror of My account › Connections: the other nex apps, Immich (since 0.15.0, the shared
      // module immich), then the interfaces.
      return (
        <>
          <OtherAppsOperator />
          <ImmichServerCard />
          <Interfaces />
        </>
      )
    case 'sign-in':
      return <SignInArea />
    case 'mail':
      return <MailArea />
    case 'storage':
      return <StorageWithKey />
    case 'ai-provider':
      return <AiProviderSettings />
    case 'accounts':
      return (
        <>
          {/* The module's list and its open invitations, then what the operator sees, then every API key. */}
          <AccountsTab />
          <WhatYouSee />
          <AllKeys />
        </>
      )
    case 'log':
      return <LogCard things={t('settings.things')} thingsDative={t('settings.thingsDative')} />
    case 'about':
      return <AboutArea />
  }
}

/** Storage and backups of the module, then nexdiary's own card "Verschlüsselung" with saving the master key. */
function StorageWithKey() {
  const server = useServerSettings()
  return (
    <StorageArea>
      <EncryptionCard
        savedAt={server.settings?.master_key_saved_at ?? null}
        onSaved={() => server.settings && server.setSettings({ ...server.settings, master_key_saved_at: new Date().toISOString() })}
      />
    </StorageArea>
  )
}
