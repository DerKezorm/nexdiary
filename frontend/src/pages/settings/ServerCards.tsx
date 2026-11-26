/**
 * The operator's cards of nexdiary that are not a module's, from the ui kit (plan "Einstellungen"): the languages
 * (Server › General), what the operator sees (Server › Accounts, the module's card with nexdiary's sentence) and the
 * card "Mail" of the shared post module with nexdiary's sentence (Server › Mail). The server's settings are read once
 * per area (`useServerSettings`).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api, ApiError, type AddressQuestion } from '../../api/client'
import { byName, forgetAddedLanguages, templateFile } from '../../i18n'
import { WhatYouSeeCard } from '../../vendor/nexkonten/AccountCards'
import { MailCard } from '../../vendor/nexpost/MailCard'
import type { PostRequest } from '../../vendor/nexpost/mailserver'
import { Button, Buttons, Card, Chip, Field } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'
import { saveAsFile } from './ui'

export type ServerSettings = {
  public_url: string
  password_login: boolean
  two_factor_required: boolean
  master_key_saved_at: string | null
  backup_schedule: 'off' | 'daily' | 'weekly' | 'monthly'
  backup_keep: number
  smtp_host: string
  smtp_port: number
  smtp_security: 'starttls' | 'tls' | 'none'
  smtp_user: string
  smtp_password_set: boolean
  smtp_from: string
  /** The name the mails come from; empty: nexdiary (post). */
  smtp_sender_name?: string
  /** Signing in with passkeys is allowed (on from the start). */
  passkeys_allowed?: boolean
  /** The last mail the server took and its last failure (read only). */
  mail_last_ok_at?: string | null
  mail_last_error?: string
  mail_last_error_at?: string | null
  api_tokens_allowed: boolean
  update_check: boolean
  storage_per_person_gb: number
  /** "Speicher für neue Konten" (plan E44), in GB; 0: no limit. */
  new_account_storage_gb: number
}

type Change = Partial<ServerSettings> & { smtp_password?: string; current_password?: string; confirm_address?: boolean }

// eslint-disable-next-line react-refresh/only-export-components
export function useServerSettings() {
  const [settings, setSettings] = useState<ServerSettings | null>(null)
  const action = useAction()
  useEffect(() => {
    api<ServerSettings>('/api/settings').then(setSettings, () => undefined)
  }, [])
  /** The switch moves at once; the server's answer confirms it, a refusal puts it back. */
  const save = async (change: Change, done?: string) => {
    const before = settings
    if (settings) setSettings({ ...settings, ...change })
    const ok = await action.run(async () => setSettings(await api<ServerSettings>('/api/settings', { method: 'PUT', body: change })), done)
    if (!ok) setSettings(before)
  }
  /** Saves at once, without moving anything first; a refusal is thrown (a question with the password). */
  const saveNow = async (change: Change) => setSettings(await api<ServerSettings>('/api/settings', { method: 'PUT', body: change }))
  const reload = useCallback(async () => setSettings(await api<ServerSettings>('/api/settings')), [])
  /** The public address, which asks first when it changes what a sign-in provider knows (409 `public_url_change`):
   * the question comes back for the page to ask; saved, null. */
  const saveAddress = async (public_url: string, confirm: boolean, done?: string): Promise<AddressQuestion | null> => {
    let question: AddressQuestion | null = null
    await action.run(async () => {
      try {
        setSettings(await api<ServerSettings>('/api/settings', { method: 'PUT', body: { public_url, confirm_address: confirm } }))
      } catch (error) {
        if (error instanceof ApiError && error.code === 'public_url_change') {
          question = { count: Number(error.values.count ?? 0), hand: Number(error.values.hand ?? 0), address: String(error.values.address ?? '') }
          return
        }
        throw error
      }
    }, done)
    return question
  }
  return { settings, save, saveNow, reload, saveAddress, setSettings, ...action }
}


/** nexdiary's client for the card "Mail" (its tab header, its errors with their codes). */
const postRequest: PostRequest = <T,>(path: string, init: Parameters<PostRequest>[1] = {}) => api<T>(path, { method: init.method, body: init.body })

/** Server › Mail: the module's card with nexdiary's sentence, which names every mail it sends (post 1.1.0, E26). */
export function MailArea() {
  const { t, i18n } = useTranslation()
  return <MailCard request={postRequest} subtitle={t('server.mailHintPost')} senderPlaceholder="diary@example.com" language={i18n.language} />
}

/** Server › Accounts: what the operator sees, the account module's card with nexdiary's sentence. */
export function WhatYouSee() {
  const { t } = useTranslation()
  return <WhatYouSeeCard t={(key, values) => t(key, values)} text={t('server.accountsHint')} />
}

type Locale = { code: string; name: string; keys: number }

/** Server › General: "Sprachen", the built-in ones and those the operator added as files (`Chip` with removing), the
 * template to download, the language code with "Sprache hochladen" level with the field. */
export function LanguagesCard() {
  const { t } = useTranslation()
  const [list, setList] = useState<Locale[]>([])
  const [code, setCode] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const action = useAction()
  const load = useCallback(() => {
    api<Locale[]>('/api/locales').then((rows) => setList(rows.sort(byName)), () => undefined)
  }, [])
  useEffect(load, [load])
  return (
    <Card id="languages" icon="Globe" title={t('server.languages')} subtitle={t('server.languagesHint')}>
      <div className="flex flex-wrap gap-2" data-testid="languages-list">
        <Chip>Deutsch · {t('server.builtIn')}</Chip>
        <Chip>English · {t('server.builtIn')}</Chip>
        {list.map((entry) => (
          <Chip
            key={entry.code}
            name={entry.name}
            onRemove={() =>
              void action.run(async () => {
                await api(`/api/locales/${entry.code}`, { method: 'DELETE' })
                forgetAddedLanguages()
                load()
              })
            }
          >
            {entry.name} ({entry.code}) · {t('server.texts', { count: entry.keys })}
          </Chip>
        ))}
      </div>
      <Buttons>
        <Button kind="secondary" icon="Download" onClick={() => saveAsFile('nexdiary-language-template.json', templateFile())}>
          {t('server.template')}
        </Button>
      </Buttons>
      <div className="max-w-sm">
        <Field
          label={t('server.languageCode')}
          value={code}
          onChange={(event) => setCode(event.target.value.trim())}
          placeholder="es"
          action={
            <Button kind="secondary" icon="Upload" disabled={!code} busy={action.busy} onClick={() => file.current?.click()}>
              {t('server.upload')}
            </Button>
          }
        />
      </div>
      <input
        ref={file}
        type="file"
        accept="application/json,.json"
        aria-label={t('server.upload')}
        className="hidden"
        onChange={(e) => {
          const chosen = e.target.files?.[0]
          e.target.value = ''
          if (!chosen) return
          void action.run(async () => {
            await api(`/api/locales/${encodeURIComponent(code)}`, { method: 'PUT', raw: chosen })
            forgetAddedLanguages()
            load()
          }, t('server.languageAdded'))
        }}
      />
      <Outcome problem={action.problem} done={action.done} />
    </Card>
  )
}
