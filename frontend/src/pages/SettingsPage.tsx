/**
 * Settings in areas, as in nexnotes: "My account" (Profile, Security, Appearance, Writing, Reminders, AI, Connections)
 * for every account, "Server" (General, Sign-in, Mail, Storage and backups, AI provider, Immich, Web Push, Accounts,
 * Log) for the operator, "About nexdiary" for everyone at the end. Each area has its own address
 * (`/einstellungen/<slug>`, `settings/areas.ts`), `/einstellungen` is the profile. An area someone may not open, or an
 * address of before (`/konto?tab=…`, `/einstellungen?tab=…`, `/ueber`), leads on with the address replaced, so the
 * navigation always marks where one is. The cards themselves stay in their files; an area only picks them.
 */
import { useTranslation } from 'react-i18next'
import { Navigate, useLocation, useParams } from 'react-router-dom'

import { useAuth } from '../state/auth'
import { AboutArea } from './AboutPage'
import { AccountArea } from './AccountPage'
import { AiCard } from './settings/AiCard'
import { areaPath, findArea, formerAccountAddress, resolveArea, type AreaSlug, type ServerSlug } from './settings/areas'
import { AttachmentsCard } from './settings/AttachmentsCard'
import { ImmichServerCard } from './settings/ImmichCards'
import { PushServerCard } from './settings/PushCards'
import { EncryptionCard, ReadinessCard } from './settings/ReadinessCards'
import { AccountsTab } from './settings/AccountsTab'
import { AccountsHintCard, ApiTokensCard, BackupsCard, LanguagesCard, MailCard, StorageCard, useServerSettings } from './settings/ServerCards'
import { LogCard } from './settings/LogArea'
import { SettingsJump, SettingsNav } from './settings/SettingsNav'
import { SignInPart } from './settings/SignInCards'

export function SettingsPage() {
  const { t } = useTranslation()
  const { me } = useAuth()
  const { area: asked } = useParams()
  const { search } = useLocation()
  if (!me) return null
  const where = resolveArea(asked, me.role, search)
  if ('redirect' in where) return <Navigate to={where.redirect} replace />
  const area = findArea(where.area)
  if (!area) return null
  return (
    <div className="page @container pt-8 pb-28 lg:pb-12">
      <div className="flex flex-col gap-5 @min-[700px]:flex-row @min-[700px]:items-start @min-[700px]:gap-8">
        <SettingsNav me={me} current={area.slug} />
        <SettingsJump me={me} current={area.slug} />
        <div className="min-w-0 flex-1 space-y-5" data-testid={`settings-area-${area.slug}`}>
          <div>
            <h1 className="font-display text-3xl font-semibold tracking-tight">{t(`settings.areas.${area.key}.title`)}</h1>
            <p className="mt-1 text-sm text-ink-2">{t(`settings.areas.${area.key}.text`)}</p>
          </div>
          <div className="space-y-6">
            <AreaContent key={area.slug} area={area.slug} />
          </div>
        </div>
      </div>
    </div>
  )
}

function AreaContent({ area }: { area: AreaSlug }) {
  switch (area) {
    case 'profil':
    case 'sicherheit':
    case 'darstellung':
    case 'schreiben':
    case 'erinnerungen':
    case 'ki':
    case 'verbindungen':
      return <AccountArea part={area} />
    case 'ueber':
      return <AboutArea />
    default:
      return <ServerArea area={area} />
  }
}

/** One area of the server, for the operator. */
function ServerArea({ area }: { area: ServerSlug }) {
  const { t } = useTranslation()
  const server = useServerSettings()
  switch (area) {
    case 'allgemein':
      return (
        <div className="space-y-6">
          <AttachmentsCard />
          <LanguagesCard />
        </div>
      )
    case 'anmeldung':
      return (
        <div className="space-y-6">
          <ReadinessCard />
          <SignInPart server={server} />
        </div>
      )
    case 'mail':
      return <MailCard server={server} />
    case 'speicher':
      return (
        <div className="space-y-6">
          <EncryptionCard
            savedAt={server.settings?.master_key_saved_at ?? null}
            onSaved={() => server.settings && server.setSettings({ ...server.settings, master_key_saved_at: new Date().toISOString() })}
          />
          <BackupsCard server={server} />
        </div>
      )
    case 'ki-anbieter':
      return <AiCard />
    case 'immich':
      return <ImmichServerCard />
    case 'web-push':
      return <PushServerCard />
    case 'konten':
      return (
        <div className="space-y-6">
          {/* The module's list and its open invitations, then nexdiary's own cards under them. */}
          <AccountsTab />
          <StorageCard server={server} />
          <AccountsHintCard />
          <ApiTokensCard server={server} />
        </div>
      )
    case 'log':
      return <LogCard things={t('settings.things')} />
  }
}

/** `/konto` of before: the server still sends people there (a new sign-in, the way back from a provider). */
export function FormerAccountAddress() {
  const { search } = useLocation()
  return <Navigate to={formerAccountAddress(search)} replace />
}

/** `/ueber` of before: "About nexdiary" is an area of the settings now. */
export function FormerAboutAddress() {
  return <Navigate to={areaPath('ueber')} replace />
}
