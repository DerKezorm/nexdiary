/**
 * My account › Notifications (plan "Einstellungen", Benachrichtigungen; before "Erinnerungen", E1): first the kit's
 * "Auf welchem Weg" (`NotifyWays`) with the ways nexdiary has: the mail address (notices of the account go there),
 * this browser (Web Push on and off, a test), the browsers with notifications (each one signed up on its own, renamed,
 * removed; the push devices of before, which come here) and "iPhone und iPad" (the paired devices, the shared module
 * geraete). Then what each paired device hears (`DevicePushCard`), nexdiary's own "Wann erinnern" (`PushCards.tsx`).
 * Last the mail when somebody shares a day with the person (the
 * module teilen's `ShareMailRow`, 0.1.3: on until switched off, kept in `profile.share_mail`).
 */
import { Share2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

import { ApiError, authApi, pushApi, type Me, type PushDevice } from '../../api/client'
import { dayOfMoment } from '../../lib/dates'
import { currentSubscription, installed, readiness, subscribe, unsubscribe, type PushReadiness } from '../../lib/push'
import { useAuth } from '../../state/auth'
import { useDevicesWay } from '../../vendor/nexgeraete'
import { ShareMailRow, useShareTexts } from '../../vendor/nexteilen'
import { Button, Buttons, Card, Field, NotifyWays, useNexuiTexts, type NotifyBrowser } from '../../vendor/nexui'
import { DevicesPush } from './DeviceParts'
import { CONNECTIONS, deviceRequest } from './deviceRequest'
import { Outcome, useAction } from './kitParts'
import { WhenCard } from './PushCards'

export function NotificationsArea({ me }: { me: Me }) {
  return (
    <>
      <WaysCard me={me} />
      <DevicesPush />
      <WhenCard me={me} />
      <ShareMailCard me={me} />
    </>
  )
}

/** The mail when somebody shares a day with the person (teilen 0.1.3, decision 8): on until switched off. It names
 * the date and who shared it, never anything of the page (D3). */
function ShareMailCard({ me }: { me: Me }) {
  const { t } = useTranslation()
  const { terms } = useShareTexts()
  const { setMe } = useAuth()
  const action = useAction()
  const on = me.profile.share_mail !== false
  const change = (next: boolean) => {
    void action.run(async () => {
      const profile = await authApi.preferences({ share_mail: next })
      setMe({ ...me, profile })
    })
  }
  const hint = me.mail === false ? t('me.shareMail.noServer') : !me.email || !me.email_confirmed ? t('me.shareMail.noAddress') : undefined
  return (
    <Card id="sharing" icon={Share2} title={terms.sharing}>
      <ShareMailRow checked={on} disabled={action.busy} hint={hint} onChange={change} />
      <Outcome problem={action.problem} values={action.values} />
    </Card>
  )
}

function WaysCard({ me }: { me: Me }) {
  const { t, i18n } = useTranslation()
  const devicesWay = useDevicesWay(deviceRequest, { href: CONNECTIONS, language: i18n.language })
  const navigate = useNavigate()
  const kit = useNexuiTexts()
  const [devices, setDevices] = useState<PushDevice[] | null>(null)
  const [key, setKey] = useState('')
  const [here, setHere] = useState<string | null>(null)
  const [state, setState] = useState<PushReadiness>(() => readiness())
  const [naming, setNaming] = useState<{ id: string; name: string } | null>(null)
  const action = useAction()
  const [browserSaid, setBrowserSaid] = useState<string | null>(null)
  /** What the last probe reached, said in place of the line of the action. */
  const [probed, setProbed] = useState<string | null>(null)

  const load = async () => {
    const found = await pushApi.state()
    setDevices(found.devices)
    setKey(found.key)
    const subscription = await currentSubscription().catch(() => null)
    setHere(subscription ? (await pushApi.lookup(subscription.endpoint)).id : null)
  }
  useEffect(() => {
    let alive = true
    pushApi.state().then(
      async (found) => {
        if (!alive) return
        setDevices(found.devices)
        setKey(found.key)
        const subscription = await currentSubscription().catch(() => null)
        const id = subscription ? (await pushApi.lookup(subscription.endpoint).catch(() => ({ id: null }))).id : null
        if (alive) setHere(id)
      },
      () => alive && setDevices([]),
    )
    return () => {
      alive = false
    }
  }, [])

  const enable = () => {
    setBrowserSaid(null)
    setProbed(null)
    void action.run(async () => {
      try {
        const subscription = await subscribe(key)
        await pushApi.add({ ...subscription, installed: installed() })
      } catch (caught) {
        setState(readiness())
        if (caught instanceof ApiError) throw caught
        const message = caught instanceof Error ? caught.message : String(caught)
        if (message === 'denied') throw new ApiError(0, 'push_denied_now')
        setBrowserSaid(t('me.push.browserSaid', { message }))
        throw new ApiError(0, 'push_browser')
      }
      await load()
    }, t('me.push.enabled'))
  }

  const remove = (device: PushDevice) => {
    setProbed(null)
    void action.run(async () => {
      await pushApi.remove(device.id)
      if (device.id === here) await unsubscribe()
      await load()
    }, t('me.push.removed', { name: device.name }))
  }

  const rename = (id: string, name: string) => {
    setProbed(null)
    void action.run(async () => {
      await pushApi.rename(id, name.trim())
      setNaming(null)
      await load()
    }, t('me.push.renamed'))
  }

  const probe = () => {
    setProbed(null)
    void action.run(async () => {
      const result = await pushApi.probe()
      const all = result.sent + result.gone + result.failed
      if (result.gone) await load()
      setProbed(result.sent === all ? t('me.push.probed') : t('me.push.probedSome', { sent: result.sent, all }))
    })
  }

  const zone = me.profile.timezone || undefined
  const listed = devices ?? []
  const signedUpHere = here !== null && listed.some((device) => device.id === here)
  const problem = action.problem === 'push_denied_now' || action.problem === 'push_browser' ? null : action.problem
  const byId = new Map(listed.map((device) => [device.id, device]))
  const items: NotifyBrowser[] = listed.map((device) => ({
    id: device.id,
    name: device.name,
    current: device.id === here,
    detail: (
      <>
        {t('me.push.since', { date: dayOfMoment(device.since, i18n.language, zone) })}
        {device.last && ` · ${t('me.push.last', { date: dayOfMoment(device.last, i18n.language, zone) })}`}
        {device.phone ? ` · ${t('me.push.phone')}` : ''}
      </>
    ),
    action: (
      <Button kind="secondary" size="sm" icon="Pencil" onClick={() => setNaming({ id: device.id, name: device.name })} testId={`push-rename-${device.id}`}>
        {t('me.push.rename')}
      </Button>
    ),
  }))
  const note = (
    <>
      <span className="block">{action.problem === 'push_denied_now' ? t('me.push.deniedNow') : t(`me.push.${state}`)}</span>
      <span className="block">{t('me.push.hintHttps')}</span>
      <span className="block">{t('me.push.hintIphone')}</span>
      {browserSaid && <span className="block text-[var(--nexui-danger)]">{browserSaid}</span>}
    </>
  )
  return (
    <NotifyWays
      mail={me.email ? { address: me.email, confirmed: Boolean(me.email_confirmed), onChange: () => navigate('/settings/profile') } : undefined}
      browser={
        devices
          ? {
              on: signedUpHere,
              onTurnOn: enable,
              onTurnOff: () => {
                const device = here ? byId.get(here) : undefined
                if (device) remove(device)
              },
              onProbe: listed.length > 0 ? probe : undefined,
              busy: action.busy,
              disabled: state !== 'ready' || !key,
              note: signedUpHere ? undefined : note,
            }
          : undefined
      }
      browsers={devices ? { items, onRemove: (id) => { const device = byId.get(id); if (device) remove(device) }, busy: action.busy } : undefined}
      devices={devicesWay}
    >
      {naming && (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            rename(naming.id, naming.name)
          }}
        >
          <Field label={t('me.push.name')} value={naming.name} onChange={(event) => setNaming({ ...naming, name: event.target.value })} autoFocus />
          <Buttons>
            <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!naming.name.trim()}>
              {t('common.save')}
            </Button>
            <Button kind="secondary" icon="X" onClick={() => setNaming(null)}>
              {t('common.cancel')}
            </Button>
          </Buttons>
        </form>
      )}
      {!signedUpHere && listed.length > 0 && (
        // A test to every device of the person, also from a browser that is not signed up itself (as before).
        <Buttons>
          <Button kind="secondary" icon="Send" busy={action.busy} onClick={probe} testId="push-probe-all">
            {kit.notifyProbe}
          </Button>
        </Buttons>
      )}
      <Outcome problem={problem} done={probed ?? action.done} values={action.values} />
    </NotifyWays>
  )
}
