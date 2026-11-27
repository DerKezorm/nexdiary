import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api, attachmentsApi, type AttachmentSettings } from '../../api/client'
import { clock } from '../../lib/attachments'
import { setLimits } from '../../lib/attachmentUpload'
import { Box, Button, Card, CheckboxRow, Field, Notice } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'

/** "3 Minuten 50": how long the last conversion took. */
function took(seconds: number, t: (key: string, values?: Record<string, unknown>) => string): string {
  const whole = Math.max(0, Math.round(seconds))
  const m = Math.floor(whole / 60)
  const s = whole % 60
  if (m === 0) return t('attachments.admin.tookSeconds', { s })
  return t(m === 1 ? 'attachments.admin.tookOneMinute' : 'attachments.admin.tookMinutes', { m, s: String(s).padStart(2, '0') })
}

/**
 * Server › General, cards 1 and 2 (plan "Einstellungen", Allgemein): "Grenzen" ("Speicher für neue Konten", the
 * limit a new account starts with, plan E44; how large a video and a recording or PDF may be; the limit of each account
 * is set under Konten › Verwalten since konten 1.1.0) and "Funktionen für alle Konten"
 * (whether HEVC videos are offered to be converted, and how the queue of the converting stands). Without ffmpeg on the
 * server the first card says so: then there are no videos and no recordings, PDFs and links still work.
 */
export function AttachmentsCard() {
  const { t } = useTranslation()
  const [settings, setSettings] = useState<AttachmentSettings | null>(null)
  const [video, setVideo] = useState('')
  const [other, setOther] = useState('')
  const [invalid, setInvalid] = useState(false)
  const limits = useAction()
  const features = useAction()
  const [loadProblem, setLoadProblem] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    attachmentsApi.settings().then(
      (found) => {
        if (!alive) return
        setSettings(found)
        setVideo(String(found.video_max_mb))
        setOther(String(found.other_max_mb))
      },
      () => alive && setLoadProblem('internal_error'),
    )
    return () => {
      alive = false
    }
  }, [])
  if (!settings) return loadProblem ? <Outcome problem={loadProblem} /> : null
  const number = (text: string) => Number(text.replace(',', '.'))
  const keep = (saved: AttachmentSettings) => {
    setSettings(saved)
    setLimits({ video_max_mb: saved.video_max_mb, other_max_mb: saved.other_max_mb, ffmpeg: saved.ffmpeg })
  }
  const save = () => {
    const videoMb = Math.round(number(video))
    const otherMb = Math.round(number(other))
    const ok = videoMb >= 1 && videoMb <= 4000 && otherMb >= 1 && otherMb <= 1000
    setInvalid(!ok)
    if (!ok) return
    void limits.run(async () => keep(await attachmentsApi.saveSettings({ video_max_mb: videoMb, other_max_mb: otherMb, convert: settings.convert })), t('settings.saved'))
  }
  const queue = settings.queue
  const running = queue?.running
  const waiting = queue?.waiting ?? 0
  const last = queue?.last
  return (
    <>
      <Card id="limits" icon="Gauge" title={t('server.limits')} subtitle={t('server.limitsHint')}>
        {!settings.ffmpeg && (
          <div role="status" data-no-ffmpeg>
            <Notice tone="warn">{t('attachments.admin.noFfmpeg')}</Notice>
          </div>
        )}
        {/* As nexnotes: each limit its own field with its own "Speichern" beside it. */}
        {(
          [
            { id: 'video', label: t('attachments.admin.video'), max: 4000, value: video, set: setVideo },
            { id: 'other', label: t('attachments.admin.other'), max: 1000, value: other, set: setOther },
          ] as const
        ).map((entry) => (
          <form
            key={entry.id}
            onSubmit={(event) => {
              event.preventDefault()
              save()
            }}
          >
            <Field
              label={entry.label}
              type="number"
              min={1}
              max={entry.max}
              value={entry.value}
              onChange={(event) => entry.set(event.target.value)}
              hints={[t('attachments.admin.mb')]}
              data-testid={`limits-${entry.id}`}
              action={
                <Button kind="secondary" icon="Check" type="submit" busy={limits.busy} testId={`limits-${entry.id}-save`}>
                  {t('common.save')}
                </Button>
              }
            />
          </form>
        ))}
        {invalid && <Notice tone="danger">{t('attachments.admin.invalid')}</Notice>}
        <Outcome problem={limits.problem} done={limits.done} values={limits.values} />
        <NewAccountsStorage />
      </Card>
      <Card id="features" icon="SlidersHorizontal" title={t('server.features')} subtitle={t('server.featuresHint')}>
        <CheckboxRow
          label={t('attachments.admin.convert')}
          hint={t('attachments.admin.convertHint')}
          checked={settings.convert}
          disabled={!settings.ffmpeg}
          testId="feature-convert"
          onChange={(convert) =>
            void features.run(async () => keep(await attachmentsApi.saveSettings({ video_max_mb: settings.video_max_mb, other_max_mb: settings.other_max_mb, convert })), t('settings.saved'))
          }
        />
        <Box title={t('attachments.admin.queue')} testId="queue">
          <p className="m-0 text-sm text-[var(--nexui-text-muted)]" data-queue>
            {running ? t('attachments.admin.queueRunning', { percent: running.progress }) : waiting === 0 ? t('attachments.admin.queueEmpty') : ''}
            {waiting > 0 && ` ${t('attachments.admin.queueWaiting', { count: waiting })}`}
            {last && ` ${t('attachments.admin.last', { length: clock(last.seconds_video), took: took(last.seconds_took, t) })}`}
          </p>
        </Box>
        <Outcome problem={features.problem} done={features.done} values={features.values} />
      </Card>
    </>
  )
}

/** "Speicher für neue Konten": the limit a new account starts with, in GB; empty means no limit. Accounts there are
 * keep theirs (their limit is set under Konten › Verwalten). Its own "Speichern", beside the field. */
function NewAccountsStorage() {
  const { t } = useTranslation()
  const [value, setValue] = useState<string | null>(null)
  const action = useAction()
  const [invalid, setInvalid] = useState(false)
  const [loadProblem, setLoadProblem] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    api<{ new_account_storage_gb: number }>('/api/settings').then(
      (found) => alive && setValue(found.new_account_storage_gb > 0 ? String(found.new_account_storage_gb) : ''),
      // Not loaded: said, as the card above says it, instead of a field that is simply not there.
      () => alive && setLoadProblem('internal_error'),
    )
    return () => {
      alive = false
    }
  }, [])
  if (value === null) return <Outcome problem={loadProblem} />
  const save = () => {
    const text = value.trim().replace(',', '.')
    const gb = text === '' ? 0 : Number(text)
    const ok = Number.isFinite(gb) && gb >= 0 && gb <= 10000
    setInvalid(!ok)
    if (!ok) return
    void action.run(async () => {
      const saved = await api<{ new_account_storage_gb: number }>('/api/settings', { method: 'PUT', body: { new_account_storage_gb: gb } })
      setValue(saved.new_account_storage_gb > 0 ? String(saved.new_account_storage_gb) : '')
    }, t('settings.saved'))
  }
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        save()
      }}
    >
      <Field
        label={t('server.newAccountStorage')}
        type="number"
        min={0}
        step="any"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        hints={[t('server.newAccountStorageHint')]}
        data-testid="new-account-storage"
        action={
          <Button kind="secondary" icon="Check" type="submit" busy={action.busy} testId="new-account-storage-save">
            {t('common.save')}
          </Button>
        }
      />
      {invalid && <Notice tone="danger">{t('server.newAccountStorageInvalid')}</Notice>}
      <Outcome problem={action.problem} done={action.done} values={action.values} />
    </form>
  )
}
