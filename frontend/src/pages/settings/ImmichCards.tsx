/**
 * Immich, the card under My account, Connections: each person connects their own Immich (address and API key; the
 * key is typed once and never shown again), switches the photos of the day on or off, saves and checks, disconnects.
 * While the operator has not allowed Immich, the card says only that.
 *
 * The operator's own card (Settings, Immich) holds the bolt: Immich off from the start, and the hosts it may
 * be reached on, one per line. It says how many people connected, never whose Immich it is.
 */
import { Image } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { immichApi, type ImmichSettings, type ImmichState } from '../../api/client'
import { Badge, Button, Buttons, Card, CheckboxRow, Field } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'

export function ImmichCard() {
  const { t } = useTranslation()
  const [state, setState] = useState<ImmichState | null>(null)
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const [suggest, setSuggest] = useState(true)
  const action = useAction()
  const [probed, setProbed] = useState<string | null>(null)

  const take = (found: ImmichState) => {
    setState(found)
    setUrl(found.url ?? '')
    setSuggest(found.suggest ?? true)
    setKey('')
  }
  useEffect(() => {
    let alive = true
    immichApi.state().then((found) => alive && take(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!state) return null
  if (!state.allowed)
    return (
      <Card id="immich" icon={Image} title={t('settings.immich.title')}>
        <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{state.account_blocked ? t('settings.immich.accountClosed') : t('settings.immich.closed')}</p>
      </Card>
    )

  /** Saves what is typed, then asks the own Immich whether it answers with the key. */
  const saveAndCheck = () => {
    setProbed(null)
    void action.run(async () => {
      const change: Parameters<typeof immichApi.save>[0] = { url: url.trim(), suggest }
      if (key.trim()) change.key = key.trim()
      take(await immichApi.save(change))
      const probe = await immichApi.probe()
      setProbed(
        probe.more
          ? t('settings.immich.probedMore', { version: probe.version, count: probe.today })
          : t('settings.immich.probed', { version: probe.version, count: probe.today }),
      )
      take(await immichApi.state())
    })
  }

  const switchSuggest = (on: boolean) => {
    setSuggest(on)
    if (!state.connected) return
    setProbed(null)
    void action.run(async () => take(await immichApi.save({ suggest: on }))).then((worked) => worked || setSuggest(!on))
  }

  const disconnect = () => {
    setProbed(null)
    void action.run(async () => {
      await immichApi.disconnect()
      take(await immichApi.state())
    }, t('settings.immich.disconnected'))
  }

  return (
    <Card id="immich" icon={Image} title={t('settings.immich.title')} subtitle={t('settings.immich.text')}>
      {state.connected && (
        <div>
          <Badge tone="on" testId="immich-connected">
            {state.email ? t('settings.immich.connectedAs', { email: state.email }) : t('settings.immich.connected')}
          </Badge>
        </div>
      )}
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault()
          saveAndCheck()
        }}
      >
        <Field label={t('settings.immich.url')} value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://photos.example.com" maxLength={255} />
        <Field
          label={t('settings.immich.key')}
          type="password"
          autoComplete="new-password"
          value={key}
          onChange={(event) => setKey(event.target.value)}
          maxLength={200}
          placeholder={state.key_set ? t('settings.immich.keyKept') : ''}
          hints={[t('settings.immich.keyHint')]}
        />
        <div className="sm:col-span-2">
          <CheckboxRow label={t('settings.immich.suggest')} hint={t('settings.immich.suggestHint')} checked={suggest} onChange={switchSuggest} testId="immich-suggest" />
        </div>
        <div className="sm:col-span-2">
          <Buttons>
            <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!url.trim() || (!key.trim() && !state.key_set)}>
              {t('settings.immich.save')}
            </Button>
            {state.connected && (
              <Button kind="danger" icon="Unplug" onClick={disconnect} disabled={action.busy}>
                {t('settings.immich.disconnect')}
              </Button>
            )}
          </Buttons>
        </div>
      </form>
      <Outcome problem={action.problem} values={action.values} done={probed ?? action.done} />
    </Card>
  )
}

export function ImmichServerCard() {
  const { t } = useTranslation()
  const [stored, setStored] = useState<ImmichSettings | null>(null)
  const [hosts, setHosts] = useState('')
  const action = useAction()

  const take = (found: ImmichSettings) => {
    setStored(found)
    setHosts(found.hosts.join(', '))
  }
  useEffect(() => {
    let alive = true
    immichApi.settings().then((found) => alive && take(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!stored) return null

  const lines = () => hosts.split(/[\s,]+/).map((line) => line.trim()).filter(Boolean)

  return (
    <Card id="immich-server" icon={Image} title={t('server.immich.title')} subtitle={t('server.immich.text')}>
      <CheckboxRow
        label={t('server.immich.allowed')}
        hint={t('server.immich.allowedHint')}
        checked={stored.allowed}
        testId="immich-allowed"
        onChange={(allowed) => void action.run(async () => take(await immichApi.saveSettings({ allowed })), t('server.immich.saved'))}
      />
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void action.run(async () => take(await immichApi.saveSettings({ hosts: lines() })), t('server.immich.saved'))
        }}
      >
        <Field
          label={t('server.immich.hosts')}
          value={hosts}
          onChange={(event) => setHosts(event.target.value)}
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          maxLength={13000}
          placeholder="photos.example.com"
          hints={[t('server.immich.hostsHint'), t('server.immich.connected', { count: stored.connected })]}
          action={
            <Button kind="secondary" icon="Check" type="submit" busy={action.busy}>
              {t('server.immich.save')}
            </Button>
          }
        />
      </form>
      <Outcome problem={action.problem} values={action.values} done={action.done} />
    </Card>
  )
}
