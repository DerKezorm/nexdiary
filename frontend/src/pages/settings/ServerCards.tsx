/**
 * The operator's part of the settings: the cards under the account list (`AccountsTab.tsx`: storage per person, the
 * sentence about what the operator sees, every API token), mail (the card of the shared module `post`), backups,
 * languages and the log; sign-in is `SignInCards.tsx`. Everything here is the server's; it applies to all. The operator
 * manages accounts and never sees what is written in them.
 */
import { Database, Download, HardDrive, Languages, Mail, Plug, RotateCcw, ScrollText, ShieldCheck, Trash2, Upload } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { api, ApiError, apiTokensApi, passwordHeader, type AddressQuestion, type AnyApiToken } from '../../api/client'
import i18n, { byName, forgetAddedLanguages, templateFile } from '../../i18n'
import { errorText } from '../../lib/errors'
import { useAuth } from '../../state/auth'
import { MAIL_FIELDS, mailErrorKey, portFor, SECURITY, SECURITY_LABELS, warnUnencrypted } from '../../vendor/nexpost/post'
import { Button, Card, Confirm, Feedback, Input, saveAsFile, Select, SubHead, Toggle, useAction } from './ui'

export type ServerSettings = {
  public_url: string
  password_login: boolean
  two_factor_required: boolean
  master_key_saved_at: string | null
  backup_schedule: 'off' | 'daily' | 'weekly'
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
}

type Change = Partial<ServerSettings> & { smtp_password?: string; current_password?: string; confirm_address?: boolean }
type Server = ReturnType<typeof useServerSettings>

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

/** The sentence of the list of 0.12.0, now a small card of its own under the module's list: the operator manages
 * accounts and never sees what is written in them. */
export function AccountsHintCard() {
  const { t } = useTranslation()
  return (
    <Card id="accounts-hint" icon={ShieldCheck} title={t('server.accountsHintTitle')}>
      <p className="text-sm text-ink-2" data-testid="accounts-hint">
        {t('server.accountsHint')}
      </p>
    </Card>
  )
}

/** How much each person may keep in photos and drafts; 0 is no limit. */
export function StorageCard({ server }: { server: Server }) {
  const { t } = useTranslation()
  const [value, setValue] = useState<string | null>(null)
  const s = server.settings
  if (!s) return null
  return (
    <Card id="storage" icon={Database} title={t('server.storage')} text={t('server.storageHint')}>
      <form
        className="flex items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          const gb = Math.max(0, Math.min(10000, Number((value ?? String(s.storage_per_person_gb)).replace(',', '.')) || 0))
          void server.save({ storage_per_person_gb: gb }, t('settings.saved'))
          setValue(null)
        }}
      >
        <Input label={t('server.storageGb')} type="number" min={0} max={10000} value={value ?? String(s.storage_per_person_gb)} onChange={setValue} className="w-32" />
        <Button type="submit" busy={server.busy}>
          {t('common.save')}
        </Button>
      </form>
      <Feedback problem={server.problem} done={server.done} />
    </Card>
  )
}

/** The switch for API tokens, and every token there is: who made it, when it was used; blocked for good on request
 * (every way out needs a latch). Never the token itself. */
export function ApiTokensCard({ server }: { server: Server }) {
  const { t, i18n } = useTranslation()
  const { busy, problem, run } = useAction()
  const [tokens, setTokens] = useState<AnyApiToken[] | null>(null)
  const [blocking, setBlocking] = useState<AnyApiToken | null>(null)
  const load = useCallback(() => {
    apiTokensApi.every().then(setTokens, () => setTokens(null))
  }, [])
  useEffect(load, [load])
  const s = server.settings
  if (!s) return null
  return (
    <Card id="api-tokens" icon={Plug} title={t('server.apiTokens.title')} text={t('server.apiTokens.text')}>
      <Toggle label={t('server.apiTokens.allow')} hint={t('server.apiTokens.allowHint')} checked={s.api_tokens_allowed} onChange={(api_tokens_allowed) => void server.save({ api_tokens_allowed })} />
      {tokens && tokens.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line text-sm" data-testid="admin-api-tokens">
          {tokens.map((token) => (
            <li key={token.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <span className="min-w-0 flex-1">
                <code className="font-mono text-xs font-semibold">{token.prefix}…</code>
                <span className="block text-xs text-muted">
                  {token.account} · {token.last_used_at ? new Date(token.last_used_at).toLocaleString(i18n.language, { dateStyle: 'short', timeStyle: 'short' }) : t('apiTokens.unused')}
                </span>
              </span>
              {token.blocked ? (
                <span className="text-xs font-semibold text-bad">{t('server.apiTokens.blocked')}</span>
              ) : (
                <Button small danger busy={busy} onClick={() => setBlocking(token)} label={t('server.apiTokens.blockNamed', { name: token.prefix, account: token.account })}>
                  {t('server.apiTokens.block')}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-muted">{t('server.apiTokens.offHint')}</p>
      <Feedback problem={problem ?? server.problem} done={server.done} />
      {blocking && (
        <Confirm
          title={t('server.apiTokens.blockTitle', { name: blocking.prefix, account: blocking.account })}
          text={t('server.apiTokens.blockText')}
          confirm={t('server.apiTokens.block')}
          danger
          onCancel={() => setBlocking(null)}
          onConfirm={async () => {
            await run(async () => {
              await apiTokensApi.block(blocking.id)
              load()
            })
            setBlocking(null)
          }}
        />
      )}
    </Card>
  )
}

/**
 * The mail server, as the shared module `post` lays the card out for every nex app (`MAIL_FIELDS`): server, port,
 * encryption (the port follows it unless typed), user, password (kept when left empty), sender address and sender name
 * (empty: nexdiary); a clear warning without encryption; a test mail; when mail went out last and the last failure.
 */
export function MailCard({ server }: { server: Server }) {
  const { t, i18n: shown } = useTranslation()
  const s = server.settings
  const [draft, setDraft] = useState<Change>({})
  /** The operator typed a port: switching the encryption leaves it alone. */
  const [portTyped, setPortTyped] = useState(false)
  const [to, setTo] = useState('')
  const test = useAction()
  if (!s) return null
  const value = { ...s, ...draft }
  const fields: Record<(typeof MAIL_FIELDS)[number], ReactNode> = {
    server: <Input key="server" label={t('mail.server')} value={value.smtp_host} onChange={(smtp_host) => setDraft({ ...draft, smtp_host })} placeholder="smtp.example.com" />,
    port: (
      <Input
        key="port"
        label={t('mail.port')}
        type="number"
        value={String(value.smtp_port)}
        onChange={(port) => {
          setPortTyped(true)
          setDraft({ ...draft, smtp_port: Number(port) })
        }}
      />
    ),
    security: (
      <Select
        key="security"
        label={t('mail.security')}
        value={value.smtp_security}
        onChange={(smtp_security) => setDraft({ ...draft, smtp_security, smtp_port: portFor(smtp_security, value.smtp_port, portTyped) })}
        options={SECURITY.map((entry) => ({ value: entry, label: t(SECURITY_LABELS[entry]) }))}
      />
    ),
    user: <Input key="user" label={t('mail.user')} value={value.smtp_user} onChange={(smtp_user) => setDraft({ ...draft, smtp_user })} />,
    password: (
      <Input
        key="password"
        label={t('mail.password')}
        type="password"
        autoComplete="new-password"
        value={draft.smtp_password ?? ''}
        onChange={(smtp_password) => setDraft({ ...draft, smtp_password })}
        hint={s.smtp_password_set ? t('mail.passwordKept') : undefined}
      />
    ),
    sender: <Input key="sender" label={t('mail.sender')} value={value.smtp_from} onChange={(smtp_from) => setDraft({ ...draft, smtp_from })} placeholder="diary@example.com" />,
    senderName: (
      <Input
        key="senderName"
        label={t('mail.senderName')}
        value={value.smtp_sender_name ?? ''}
        onChange={(smtp_sender_name) => setDraft({ ...draft, smtp_sender_name })}
        hint={t('mail.senderNameHint')}
        maxLength={120}
      />
    ),
  }
  const warn = warnUnencrypted({ security: value.smtp_security, user: value.smtp_user, password: draft.smtp_password ?? '', passwordSet: s.smtp_password_set })
  return (
    <Card id="mail" icon={Mail} title={t('server.mail')} text={t('server.mailHint')}>
      {!s.smtp_host && <p className="text-sm text-muted">{t('mail.noServer')}</p>}
      <form
        className="grid gap-3 sm:grid-cols-2"
        data-testid="mail-form"
        onSubmit={(event) => {
          event.preventDefault()
          void server.save(draft, t('settings.saved')).then(() => {
            setDraft({})
            setPortTyped(false)
          })
        }}
      >
        {MAIL_FIELDS.map((field) => fields[field])}
        {warn && (
          <p role="note" className="rounded-xl border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn sm:col-span-2" data-testid="mail-unencrypted">
            {t('mail.warningUnencrypted')}
          </p>
        )}
        <div className="sm:col-span-2">
          <Button type="submit" primary busy={server.busy}>
            {t('common.save')}
          </Button>
        </div>
      </form>
      <Feedback problem={server.problem} done={server.done} />
      <SubHead title={t('server.mailTestTitle')} />
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          void test.run(() => api('/api/settings/mail-test', { method: 'POST', body: { to } }), t('mail.testSent', { email: to.trim() }))
        }}
      >
        <Input label={t('account.email')} type="email" value={to} onChange={setTo} placeholder="jule@example.com" className="min-w-60 flex-1" />
        <Button type="submit" busy={test.busy} disabled={!to.trim()}>
          {t('mail.test')}
        </Button>
      </form>
      <Feedback problem={test.problem} done={test.done} />
      {(s.mail_last_ok_at || s.mail_last_error) && (
        <p className="text-xs text-muted" data-testid="mail-last">
          {s.mail_last_ok_at && t('mail.lastOk', { when: new Date(s.mail_last_ok_at).toLocaleString(shown.language, { dateStyle: 'short', timeStyle: 'short' }) })}
          {s.mail_last_ok_at && s.mail_last_error && ' · '}
          {s.mail_last_error && (
            <span className="text-bad">
              {t('mail.lastError', {
                error: mailErrorText(s.mail_last_error),
                when: s.mail_last_error_at ? new Date(s.mail_last_error_at).toLocaleString(shown.language, { dateStyle: 'short', timeStyle: 'short' }) : '',
              })}
            </span>
          )}
        </p>
      )}
    </Card>
  )
}

/** The last failure of the mail server in words: a code of `post` by its sentence, an older one as nexdiary says it. */
function mailErrorText(code: string): string {
  const key = mailErrorKey(code)
  return key === 'mail.error.unknown' ? errorText(code) : i18n.t(key)
}

type Backup = { name: string; size: number; created: string; kind: string; note: string; accounts: number; files: number; version: string; uploaded?: boolean }
type Brief = { usable: boolean; too_new: boolean; other_master_key: boolean; accounts: number; files: number; would_add: number; would_change: number; would_remove: number; damaged: string[]; created: string }

export function BackupsCard({ server }: { server: Server }) {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const [list, setList] = useState<Backup[]>([])
  const [brief, setBrief] = useState<(Brief & { name: string }) | null>(null)
  const [asking, setAsking] = useState<{ kind: 'restore' | 'download' | 'delete' | 'upload'; name: string; file?: File } | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const [keep, setKeep] = useState<string | null>(null)
  const [restarting, setRestarting] = useState(false)
  const [uploaded, setUploaded] = useState(false)
  const action = useAction()
  const load = useCallback(() => {
    api<Backup[]>('/api/backups').then(setList, () => undefined)
  }, [])
  useEffect(load, [load])
  const s = server.settings
  if (!s) return null
  const size = (bytes: number) => (bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`)
  const icon = 'rounded-full p-1.5 text-muted hover:bg-sheet hover:text-ink'
  return (
    <Card id="backups" icon={HardDrive} title={t('server.backups')} text={t('server.backupsHint')}>
      <div className="flex flex-wrap items-end gap-3">
        <Select
          label={t('server.schedule')}
          value={s.backup_schedule}
          onChange={(backup_schedule) => void server.save({ backup_schedule })}
          options={[
            { value: 'off', label: t('server.off') },
            { value: 'daily', label: t('server.daily') },
            { value: 'weekly', label: t('server.weekly') },
          ]}
          className="w-48"
        />
        <form
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            void server.save({ backup_keep: Math.max(1, Math.min(365, Number(keep ?? s.backup_keep) || 7)) }, t('settings.saved'))
          }}
        >
          <Input label={t('server.keep')} type="number" min={1} max={365} value={keep ?? String(s.backup_keep)} onChange={setKeep} className="w-28" />
          <Button type="submit" busy={server.busy}>
            {t('common.save')}
          </Button>
        </form>
      </div>
      <Feedback problem={server.problem} done={server.done} />
      <div className="flex flex-wrap gap-2">
        <Button
          primary
          busy={action.busy}
          onClick={() =>
            void action.run(async () => {
              await api('/api/backups', { method: 'POST', body: { note: '' } })
              load()
            }, t('server.backupMade'))
          }
        >
          {t('server.backupNow')}
        </Button>
        <input
          ref={picker}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          aria-label={t('server.uploadBackup')}
          onChange={(event) => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (file) setAsking({ kind: 'upload', name: file.name, file })
          }}
        />
        <Button onClick={() => picker.current?.click()}>
          <Upload size={16} />
          {t('server.uploadBackup')}
        </Button>
      </div>
      <p className="text-xs text-muted">{t('server.withoutMasterKey')}</p>
      <ul className="space-y-2 text-sm">
        {list.length === 0 && <li className="text-muted">{t('server.noBackups')}</li>}
        {list.map((entry) => (
          <li key={entry.name} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-sheet-2/50 px-4 py-2.5">
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">{new Date(entry.created).toLocaleString(i18n.language)}</span>
              <span className="block text-xs text-muted">
                {entry.uploaded ? t('server.uploaded') : t(`server.kinds.${entry.kind}`)} · {t('server.backupContent', { accounts: t('server.countAccounts', { count: entry.accounts }), files: t('server.countFiles', { count: entry.files }) })} · {size(entry.size)} · {entry.version}
              </span>
            </span>
            <button type="button" className={icon} title={t('server.check')} aria-label={t('server.check')} onClick={() => void action.run(async () => setBrief({ ...(await api<Brief>(`/api/backups/${entry.name}/check`, { method: 'POST' })), name: entry.name }))}>
              <ShieldCheck size={16} />
            </button>
            <button type="button" className={icon} title={t('server.download')} aria-label={t('server.download')} onClick={() => setAsking({ kind: 'download', name: entry.name })}>
              <Download size={16} />
            </button>
            <button type="button" className={icon} title={t('server.restore')} aria-label={t('server.restore')} onClick={() => setAsking({ kind: 'restore', name: entry.name })}>
              <RotateCcw size={16} />
            </button>
            <button type="button" className={icon + ' hover:text-bad'} title={t('server.deleteBackup')} aria-label={t('server.deleteBackup')} onClick={() => setAsking({ kind: 'delete', name: entry.name })}>
              <Trash2 size={16} />
            </button>
          </li>
        ))}
      </ul>
      {brief && (
        <p className={'rounded-xl border px-4 py-3 text-sm ' + (brief.usable ? 'border-accent/40 bg-accent-soft/50' : 'border-bad/40 bg-bad/10 text-bad')}>
          {brief.usable
            ? t('server.checkOk', { accounts: t('server.countAccounts', { count: brief.accounts }), files: t('server.countFiles', { count: brief.files }), add: t('server.countFiles', { count: brief.would_add }), remove: t('server.countFiles', { count: brief.would_remove }) })
            : brief.too_new
              ? t('server.checkNewer')
              : brief.other_master_key
                ? t('server.checkOtherKey')
                : t('server.checkBad')}
        </p>
      )}
      {uploaded && <p className="rounded-xl border border-accent/40 bg-accent-soft/50 px-4 py-3 text-sm">{t('server.uploadedHint')}</p>}
      {restarting && <p className="rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">{t('server.restarting')}</p>}
      <Feedback problem={action.problem} done={action.done} />
      {asking && (
        <Confirm
          title={t(`server.confirm.backup_${asking.kind}.title`)}
          text={t(`server.confirm.backup_${asking.kind}.text`)}
          confirm={t(`server.confirm.backup_${asking.kind}.button`)}
          danger={asking.kind !== 'download'}
          password={me?.sign_in === 'password'}
          onCancel={() => setAsking(null)}
          onConfirm={async (password) => {
            if (asking.kind === 'download') {
              const blob = await api<Blob>(`/api/backups/${asking.name}/download`, { method: 'POST', body: { password }, blob: true })
              saveAsFile(asking.name, blob)
            }
            if (asking.kind === 'delete') {
              await api(`/api/backups/${asking.name}`, { method: 'DELETE', body: { password } })
              load()
            }
            if (asking.kind === 'upload' && asking.file) {
              await api('/api/backups/upload', { method: 'POST', raw: asking.file, headers: { 'X-Nexdiary-Password': passwordHeader(password) } })
              load()
              setUploaded(true)
            }
            if (asking.kind === 'restore') {
              await api(`/api/backups/${asking.name}/restore`, { method: 'POST', body: { password } })
              setRestarting(true)
              window.setTimeout(() => window.location.reload(), 8000)
            }
            setAsking(null)
          }}
        />
      )}
    </Card>
  )
}

type Locale = { code: string; name: string; keys: number }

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
  const chip = 'flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold'
  return (
    <Card id="languages" icon={Languages} title={t('server.languages')} text={t('server.languagesHint')}>
      <div className="flex flex-wrap gap-2">
        <span className={chip + ' border-line text-ink-2'}>Deutsch · {t('server.builtIn')}</span>
        <span className={chip + ' border-line text-ink-2'}>English · {t('server.builtIn')}</span>
        {list.map((entry) => (
          <span key={entry.code} className={chip + ' border-accent/40 text-ink'}>
            {entry.name} ({entry.code}) · {t('server.texts', { count: entry.keys })}
            <button
              type="button"
              aria-label={t('server.removeLanguage', { name: entry.name })}
              className="text-muted hover:text-bad"
              onClick={() =>
                void action.run(async () => {
                  await api(`/api/locales/${entry.code}`, { method: 'DELETE' })
                  forgetAddedLanguages()
                  load()
                })
              }
            >
              <Trash2 size={12} />
            </button>
          </span>
        ))}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <Button onClick={() => saveAsFile('nexdiary-language-template.json', templateFile())}>
          <Download size={16} />
          {t('server.template')}
        </Button>
        <Input label={t('server.languageCode')} value={code} onChange={(value) => setCode(value.trim())} placeholder="es" className="w-28" />
        <Button disabled={!code} busy={action.busy} onClick={() => file.current?.click()}>
          <Upload size={16} />
          {t('server.upload')}
        </Button>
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
      </div>
      <Feedback problem={action.problem} done={action.done} />
    </Card>
  )
}

type LogLine = { time: string; level: string; logger: string; message: string }
type LogMode = { mode: string; until: string | null; fixed_by_env: boolean; modes: string[] }

export function LogCard() {
  const { t } = useTranslation()
  const [lines, setLines] = useState<LogLine[] | null>(null)
  const [level, setLevel] = useState('')
  const [words, setWords] = useState('')
  const [mode, setMode] = useState<LogMode | null>(null)
  const [clearing, setClearing] = useState(false)
  const action = useAction()
  const load = useCallback(() => {
    api<LogLine[]>('/api/logs', { query: { level: level || undefined, search: words.trim() || undefined, limit: 300 } }).then(setLines, () => undefined)
  }, [level, words])
  useEffect(() => {
    const timer = window.setTimeout(load, 250)
    return () => window.clearTimeout(timer)
  }, [load])
  useEffect(() => {
    api<LogMode>('/api/logs/level').then(setMode, () => undefined)
  }, [])
  const tone = (line: LogLine) => (line.level === 'ERROR' || line.level === 'CRITICAL' ? 'text-bad' : line.level === 'WARNING' ? 'text-warn' : '')
  return (
    <Card id="log" icon={ScrollText} title={t('server.log')} text={t('server.logHint')}>
      <div className="flex flex-wrap items-end gap-2">
        <Select
          label={t('server.level')}
          value={level}
          onChange={setLevel}
          options={[
            { value: '', label: t('server.allLevels') },
            { value: 'INFO', label: 'INFO' },
            { value: 'WARNING', label: 'WARNING' },
            { value: 'ERROR', label: 'ERROR' },
          ]}
          className="w-40"
        />
        <Input label={t('server.logSearch')} value={words} onChange={setWords} className="min-w-40 flex-1" />
        <Button onClick={load}>{t('server.refresh')}</Button>
      </div>
      <div className="max-h-[28rem] overflow-auto rounded-xl border border-line font-mono text-xs" role="log">
        {lines?.length === 0 && <p className="px-4 py-2.5 text-muted">{t('server.logEmpty')}</p>}
        {lines?.map((line, index) => (
          <div key={index} className={'flex gap-4 border-b border-line px-4 py-2 break-words whitespace-pre-wrap last:border-b-0 ' + tone(line)}>
            <span className="w-36 shrink-0 text-muted">{line.time}</span>
            <span className="min-w-0">
              {line.level} <span className="text-muted">{line.logger}</span> {line.message}
            </span>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        {mode && (
          <label className="block text-sm">
            <span className="font-semibold">{t('server.detail')}</span>
            <select
              className="mt-1 block h-11 w-56 rounded-xl border border-line bg-sheet px-3 text-ink"
              value={mode.mode}
              disabled={mode.fixed_by_env}
              onChange={(e) => void action.run(async () => setMode(await api<LogMode>('/api/logs/level', { method: 'PUT', body: { mode: e.target.value, minutes: e.target.value === 'detailed' || e.target.value === 'trace' ? 60 : 0 } })))}
            >
              {mode.modes.map((value) => (
                <option key={value} value={value}>
                  {t(`server.levels.${value}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        <a href="/api/logs/download" className="inline-flex h-10 items-center justify-center gap-2 rounded-full border border-line px-4 text-sm font-semibold text-ink-2 hover:bg-sheet-2">
          <Download size={16} />
          {t('server.download')}
        </a>
        <Button onClick={() => setClearing(true)}>
          <Trash2 size={15} /> {t('server.logClear')}
        </Button>
      </div>
      {mode?.until && <p className="text-xs text-muted">{t('server.logUntil', { time: new Date(mode.until).toLocaleTimeString() })}</p>}
      <Feedback problem={action.problem} done={action.done} />
      {clearing && (
        <Confirm
          title={t('server.logClear')}
          text={t('server.logClearText')}
          confirm={t('server.logClear')}
          danger
          onCancel={() => setClearing(false)}
          onConfirm={async () => {
            await api('/api/logs', { method: 'DELETE' })
            setClearing(false)
            setLines([])
          }}
        />
      )}
    </Card>
  )
}
