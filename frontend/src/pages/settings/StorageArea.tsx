/**
 * Server › Storage and backups: the cards "Speicher" and "Sicherung" of the shared module sicherung
 * (`vendor/nexsicherung`, bauplaene/sicherung 1.0.1) over its routes (`/api/server/storage`), then nexdiary's own card
 * "Verschlüsselung" (the master key). nexdiary hands the module its sentence of what a backup holds, the counts of an
 * entry and what a restore changes in the media folder.
 */
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { tabId } from '../../api/client'
import { useAuth } from '../../state/auth'
import { StorageArea as SharedStorageArea } from '../../vendor/nexsicherung/StorageArea'
import { makeSicherungApi, type Brief, type Entry } from '../../vendor/nexsicherung/sicherung'
import { languageOf } from '../../vendor/nexui'

/** nexdiary's own client for the module: every request names its tab (changes are refused without it). */
const api = makeSicherungApi((path, init) => {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  headers.set('X-Nexdiary-Client', tabId())
  return fetch(path, { ...init, headers })
}, '/api/server/storage')

const number = (value: unknown) => (typeof value === 'number' ? value : 0)

/** The times of the cards in the person's own time zone (`profile.timezone`), as everywhere in nexdiary. */
function inZone(iso: string, language: string, zone?: string | null): string {
  const moment = new Date(iso)
  if (Number.isNaN(moment.getTime())) return iso
  const options: Intl.DateTimeFormatOptions = { dateStyle: 'medium', timeStyle: 'short' }
  try {
    return moment.toLocaleString(language, zone ? { ...options, timeZone: zone } : options)
  } catch {
    return moment.toLocaleString(language, options)
  }
}

export function StorageArea({ children }: { children?: ReactNode }) {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const facts = (entry: Entry) =>
    entry.facts && ('accounts' in entry.facts || 'files' in entry.facts)
      ? t('server.backupContent', {
          accounts: t('server.countAccounts', { count: number(entry.facts.accounts) }),
          files: t('server.countFiles', { count: number(entry.facts.files) }),
        })
      : null
  const details = (brief: Brief) => {
    const found = brief.details ?? {}
    return (
      <p className="m-0 text-sm" data-testid="restore-files">
        {t('server.restoreWould', {
          add: t('server.countFiles', { count: number(found.would_add) }),
          change: t('server.countFiles', { count: number(found.would_change) }),
          remove: t('server.countFiles', { count: number(found.would_remove) }),
        })}
      </p>
    )
  }
  return (
    <SharedStorageArea
      app="nexdiary"
      things={t('settings.things')}
      holds={t('server.backupHolds')}
      api={api}
      password={me?.sign_in === 'password'}
      facts={facts}
      details={details}
      language={languageOf(i18n.language)}
      when={(iso, language) => inZone(iso, language, me?.profile.timezone)}
      blockedText={{ backup_other_master_key: { de: i18n.getFixedT('de')('server.otherMasterKey'), en: i18n.getFixedT('en')('server.otherMasterKey') } }}
    >
      {children}
    </SharedStorageArea>
  )
}
