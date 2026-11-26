/**
 * Web Push and reminders, built from the ui kit (plan "Einstellungen"): My account › Notifications begins with the
 * kit's "Auf welchem Weg" (`NotifyWays`: the mail address, this browser on or off with a test, every browser of the
 * person with "Rename" and "Remove"; `NotificationsArea.tsx`), then nexdiary's "Wann erinnern" (never, every day at a
 * time, after a pause; not on a day with a note; with the question of the day; how it looks). Server › General has the
 * operator's card "Web Push" (E13: ready and how many devices, the contact for the push services, the key pair, more
 * push services beyond the known ones).
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { pushApi, type Me, type PushSettings, type Reminder, type ReminderMode } from '../../api/client'
import { LogoMark } from '../../components/Logo'
import { useAuth } from '../../state/auth'
import { Badge, Box, Button, Card, CheckboxRow, Field, Segment } from '../../vendor/nexui'
import { Outcome, PasswordConfirm, useAction } from './kitParts'

const DEFAULT_REMINDER: Reminder = { mode: 'daily', time: '20:30', days: 2, skip_if_written: true, with_prompt: true, goal_risk: false }

/** "Wann erinnern": when and how the person is reminded to write. */
export function WhenCard({ me }: { me: Me }) {
  const { t } = useTranslation()
  const { setMe } = useAuth()
  const stored = me.profile.reminder ?? DEFAULT_REMINDER
  const [reminder, setReminder] = useState<Reminder>(stored)
  const action = useAction()

  const change = (next: Partial<Reminder>) => {
    const merged = { ...reminder, ...next }
    setReminder(merged)
    void action.run(async () => {
      const saved = await pushApi.reminder(next)
      setReminder(saved)
      setMe({ ...me, profile: { ...me.profile, reminder: saved } })
    }).then((worked) => worked || setReminder(stored))
  }

  const goalRisk = reminder.goal_risk === true
  const asked = reminder.with_prompt ? t('me.remind.asked', { question: t('me.remind.example') }) : ''
  const preview = (reminder.mode === 'pause' ? t('me.remind.pauseText', { count: reminder.days }) : t('me.remind.dailyText')) + asked
  const goalPreview = t('me.remind.goalText', { count: 2 }) + asked

  return (
    <Card id="remind-when" icon="Bell" title={t('me.remind.title')} subtitle={t('me.remind.text')}>
      <Segment<ReminderMode>
        label={t('me.remind.title')}
        hideLabel
        value={reminder.mode}
        onChange={(mode) => change({ mode })}
        options={[
          { value: 'never', label: t('me.remind.never') },
          { value: 'daily', label: t('me.remind.daily') },
          { value: 'pause', label: t('me.remind.pause') },
        ]}
        testId="remind-mode"
      />
      <CheckboxRow label={t('me.remind.goalRisk')} hint={t('me.remind.goalRiskHint')} checked={goalRisk} onChange={(goal_risk) => change({ goal_risk })} />
      {(reminder.mode !== 'never' || goalRisk) && (
        <>
          <div className="flex flex-wrap items-start gap-4">
            {reminder.mode === 'pause' && (
              <div className="w-28">
                <Field
                  label={t('me.remind.days')}
                  type="number"
                  min={1}
                  max={30}
                  value={String(reminder.days)}
                  onChange={(event) => {
                    const days = Math.round(Number(event.target.value))
                    if (days >= 1 && days <= 30) change({ days })
                  }}
                />
              </div>
            )}
            <div className="w-36">
              <Field
                label={t('me.remind.time')}
                type="time"
                value={reminder.time}
                onChange={(event) => {
                  if (/^\d{2}:\d{2}$/.test(event.target.value)) change({ time: event.target.value })
                }}
              />
            </div>
          </div>
          {reminder.mode === 'daily' && (
            <CheckboxRow label={t('me.remind.skip')} hint={t('me.remind.skipHint')} checked={reminder.skip_if_written} onChange={(skip_if_written) => change({ skip_if_written })} />
          )}
          <CheckboxRow label={t('me.remind.withPrompt')} hint={t('me.remind.withPromptHint')} checked={reminder.with_prompt} onChange={(with_prompt) => change({ with_prompt })} />
          {reminder.mode !== 'never' && <Preview title={t('me.remind.preview')} time={reminder.time} text={preview} id="reminder-preview" />}
          {goalRisk && <Preview title={reminder.mode === 'never' ? t('me.remind.preview') : t('me.remind.previewGoal')} time={reminder.time} text={goalPreview} id="reminder-preview-goal" />}
        </>
      )}
      <Outcome problem={action.problem} values={action.values} />
    </Card>
  )
}

/** How a reminder looks on the lock screen: nexdiary's own picture of it, inside the kit's box. */
function Preview({ title, time, text, id }: { title: string; time: string; text: string; id: string }) {
  return (
    <Box title={title}>
      <div className="flex max-w-sm items-start gap-3 rounded-[12px] bg-[var(--nexui-surface-raised)] p-3.5" data-testid={id}>
        <LogoMark size={36} />
        <div className="min-w-0 text-sm">
          <div className="flex justify-between gap-3">
            <span className="font-semibold">nexdiary</span>
            <span className="text-xs text-[var(--nexui-text-muted)]">{time}</span>
          </div>
          <p className="m-0 text-[var(--nexui-text-muted)]">{text}</p>
        </div>
      </div>
    </Box>
  )
}

/** Server › General: "Web Push" for everybody on this server (plan E13: a card, no area of its own). */
export function PushServerCard() {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [stored, setStored] = useState<PushSettings | null>(null)
  const [contact, setContact] = useState('')
  const [hosts, setHosts] = useState('')
  const [asking, setAsking] = useState(false)
  const action = useAction()

  const take = (found: PushSettings) => {
    setStored(found)
    setContact(found.contact)
    setHosts(found.hosts.join(', '))
  }
  useEffect(() => {
    let alive = true
    pushApi.settings().then((found) => alive && take(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!stored) return null

  const lines = () => hosts.split(/[\s,]+/).map((line) => line.trim()).filter(Boolean)
  return (
    <Card id="web-push" icon="BellRing" title={t('server.push.title')} subtitle={t('server.push.text')}>
      <div>
        <Badge tone="on" testId="push-ready">
          {t('server.push.ready', { count: stored.devices })}
        </Badge>
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void action.run(async () => take(await pushApi.saveSettings({ contact: contact.trim() })), t('server.push.saved'))
        }}
      >
        <Field
          label={t('server.push.contact')}
          value={contact}
          onChange={(event) => setContact(event.target.value)}
          placeholder={stored.contact_used}
          hints={[t('server.push.contactHint')]}
          action={
            <Button kind="secondary" icon="Check" type="submit" busy={action.busy}>
              {t('common.save')}
            </Button>
          }
        />
      </form>
      <Box
        title={t('server.push.keys')}
        hint={t('server.push.keysText')}
        actions={
          <>
            <Button kind="danger" icon="RotateCcw" onClick={() => setAsking(true)} testId="push-renew">
              {t('server.push.renew')}
            </Button>
            <Button
              kind="secondary"
              icon="Send"
              busy={action.busy}
              onClick={() =>
                void action.run(async () => {
                  await pushApi.probe()
                  take(await pushApi.settings())
                }, t('me.push.probed'))
              }
            >
              {t('server.push.probe')}
            </Button>
          </>
        }
      >
        <code className="block rounded-[9px] bg-[var(--nexui-surface-raised)] px-3 py-1.5 font-mono text-xs break-all text-[var(--nexui-text-muted)]">{stored.key}</code>
      </Box>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void action.run(async () => take(await pushApi.saveSettings({ hosts: lines() })), t('server.push.saved'))
        }}
      >
        <Field
          label={t('server.push.hosts')}
          value={hosts}
          onChange={(event) => setHosts(event.target.value)}
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          maxLength={6000}
          placeholder="push.example.com"
          hints={[t('server.push.hostsHint')]}
          action={
            <Button kind="secondary" icon="Check" type="submit" busy={action.busy}>
              {t('server.push.save')}
            </Button>
          }
        />
      </form>
      <p className="m-0 text-xs leading-relaxed text-[var(--nexui-text-muted)]">{t('server.push.out')}</p>
      <Outcome problem={action.problem} values={action.values} done={action.done} />
      {asking && (
        <PasswordConfirm
          title={t('server.push.renewTitle')}
          text={t('server.push.renewText')}
          confirm={t('server.push.renew')}
          icon="RotateCcw"
          danger
          password={me?.sign_in === 'password'}
          onCancel={() => setAsking(false)}
          onConfirm={async (password) => {
            take(await pushApi.renew(password))
            setAsking(false)
            void action.run(async () => undefined, t('server.push.renewed'))
          }}
        />
      )}
    </Card>
  )
}

