/**
 * The cards of the shared key module (schluessel 1.0.0, plan "Einstellungen") with nexdiary's words: "API-Schlüssel" in
 * My account › Connections (reading only, the names sealed with the owner's key), "Schnittstellen" in Server › General
 * (the switch "Programmschnittstelle (API) für Mitglieder"), "API-Schlüssel aller Konten" in Server › Accounts (the
 * account and the first characters, never what a person called a token). The switch "MCP-Zugang" carries the
 * operator's settings of the module mcp below it (`McpOperator`); the card "KI-Werkzeuge (MCP)" is in `McpCards.tsx`. The
 * routes are the module's under `/api/connections`; the older ways
 * (`/api/api-tokens`, `/api/admin/api-tokens`) stay for scripts.
 */
import { useTranslation } from 'react-i18next'

import { useAuth } from '../../state/auth'
import { AllKeysCard, ApiKeysCard, InterfacesCard } from '../../vendor/nexschluessel'
import { keyRequest } from './keyRequest'
import { McpOperator } from './McpCards'

/** Where the programming interface is described. */
const DOCS = 'https://github.com/DerKezorm/nexdiary/blob/main/docs/api.md'

const when = (iso: string, language: string) => new Date(iso).toLocaleDateString(language, { dateStyle: 'medium' })

/** My account › Connections, place 5: "API-Schlüssel". */
export function ConnectionKeys() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  return (
    <ApiKeysCard
      request={keyRequest}
      things={t('settings.things')}
      thingsDative={t('settings.thingsDative')}
      docsHref={DOCS}
      securityHref="/settings/security"
      operator={me?.role === 'operator'}
      language={i18n.language}
      when={when}
    />
  )
}

/** Server › General, place 3: "Schnittstellen". */
export function Interfaces() {
  const { i18n } = useTranslation()
  return <InterfacesCard request={keyRequest} docsHref={DOCS} language={i18n.language} after={{ mcp: <McpOperator /> }} />
}

/** Server › Accounts, place 4: "API-Schlüssel aller Konten". */
export function AllKeys() {
  const { i18n } = useTranslation()
  return <AllKeysCard request={keyRequest} language={i18n.language} when={when} />
}
