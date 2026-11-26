/**
 * "KI zum Ausformulieren", the card under Settings, AI: the operator chooses one service for the
 * whole family (none from the start), with its address, key (for a local model only where its service asks for one)
 * and model, and tries it. The key is typed once and never shown again; a new address or another kind of service
 * forgets it (the server does that). Nobody else can set this.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { aiApi, type AiModel, type AiProvider, type AiSettings } from '../../api/client'
import { AI_PROVIDERS, LOCAL_URL, MESSAGES_URL, providerName } from '../../lib/aiProviders'
import { Button, Buttons, Card, CheckboxRow, Field, Notice, Segment, SelectField } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'

export function AiCard() {
  const { t, i18n } = useTranslation()
  const [stored, setStored] = useState<AiSettings | null>(null)
  const [chosen, setChosen] = useState<AiProvider>('none')
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const [model, setModel] = useState('')
  const [models, setModels] = useState<AiModel[] | null>(null)
  const action = useAction()
  const listing = useAction()
  const [probed, setProbed] = useState<number | null>(null)

  const take = (found: AiSettings) => {
    setStored(found)
    setChosen(found.provider)
    setUrl(found.provider === 'local' && !found.url ? LOCAL_URL : found.url)
    setModel(found.model)
    setKey('')
  }
  useEffect(() => {
    let alive = true
    aiApi.settings().then((found) => alive && take(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!stored) return null

  const choose = (provider: AiProvider) => {
    setChosen(provider)
    setModels(null)
    action.clear()
    listing.clear()
    setProbed(null)
    // Back to what is stored for it, or a sensible start; nothing is saved before "Save".
    if (provider === stored.provider) {
      setUrl(stored.url || (provider === 'local' ? LOCAL_URL : ''))
      setModel(stored.model)
    } else {
      setUrl(provider === 'local' ? LOCAL_URL : '')
      setModel('')
    }
    setKey('')
    // "Keine KI" needs nothing else: it counts at once.
    if (provider === 'none') void action.run(async () => take(await aiApi.save({ provider: 'none' })), t('server.ai.saved'))
  }

  const address = chosen === 'messages' ? MESSAGES_URL : url.trim()
  const keyKept = stored.key_set && stored.provider === chosen && (chosen === 'messages' || stored.url === address || stored.url === `${address}/`)

  /** Saves what is typed, then asks the stored service one tiny question with nothing of a diary in it. */
  const saveAndTry = () => {
    setProbed(null)
    void action.run(async () => {
      const change: Parameters<typeof aiApi.save>[0] = { provider: chosen, url: address, model: model.trim() }
      if (key.trim()) change.key = key.trim()
      take(await aiApi.save(change))
      const { seconds } = await aiApi.probe()
      setProbed(seconds)
    })
  }

  return (
    <Card id="ai-provider" icon="Sparkles" title={t('server.ai.title')} subtitle={t('server.ai.text')}>
      <Segment<AiProvider>
        label={t('server.ai.which')}
        value={chosen}
        onChange={(provider) => provider !== chosen && choose(provider)}
        options={AI_PROVIDERS.map((provider) => ({ value: provider, label: providerName(provider, t) }))}
        hints={[t(`server.ai.${chosen}Note`)]}
        testId="ai-provider-choice"
      />
      {chosen !== 'none' && (
        <form
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault()
            saveAndTry()
          }}
        >
          {chosen !== 'messages' && <Field label={t('server.ai.address')} value={url} onChange={(event) => setUrl(event.target.value)} placeholder={chosen === 'local' ? LOCAL_URL : 'https://api.example.com/v1'} />}
          {/* A local model takes a key too, where its service asks for one (LiteLLM in the own network). */}
          <Field
            label={chosen === 'local' ? t('server.ai.keyOptional') : t('server.ai.key')}
            type="password"
            autoComplete="new-password"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            placeholder={keyKept ? t('server.ai.keyKept') : ''}
            hints={chosen === 'local' ? [t('server.ai.keyLocalHint')] : []}
          />
          {models ? (
            <SelectField
              label={t('server.ai.pick')}
              value={model}
              onChange={(event) => setModel(event.target.value)}
              options={[...(models.some((entry) => entry.id === model) ? [] : [{ value: model, label: model || '…' }]), ...models.map((entry) => ({ value: entry.id, label: entry.name || entry.id }))]}
            />
          ) : (
            <Field label={t('server.ai.model')} value={model} onChange={(event) => setModel(event.target.value)} placeholder={chosen === 'local' ? 'llama3.1:8b' : ''} />
          )}
          <div className="sm:col-span-2">
            <Buttons>
              <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!address || !model.trim()}>
                {t('server.ai.saveTry')}
              </Button>
              {/* The models the service offers, with what is typed: the list is the test that address and key are right. */}
              <Button
                kind="secondary"
                icon="RefreshCw"
                busy={listing.busy}
                disabled={!address}
                onClick={() =>
                  void listing.run(async () =>
                    setModels(await aiApi.models({ provider: chosen, url: address, ...(key.trim() ? { key: key.trim() } : {}) })),
                  )
                }
              >
                {t('server.ai.models')}
              </Button>
            </Buttons>
          </div>
        </form>
      )}
      <Outcome problem={listing.problem} values={listing.values} />
      {chosen !== 'none' && chosen !== 'local' && <Notice tone="warn">{t('server.ai.outgoing')}</Notice>}
      {/* The second bolt: without it nobody can have the day before written up on its own, whatever they choose. */}
      {stored.provider !== 'none' && (
        <CheckboxRow
          label={t('server.ai.autoAllowed')}
          hint={t('server.ai.autoAllowedHint')}
          checked={Boolean(stored.auto_allowed)}
          testId="ai-auto-allowed"
          onChange={(auto_allowed) => void action.run(async () => take(await aiApi.save({ auto_allowed })), t('server.ai.saved'))}
        />
      )}
      <Outcome
        problem={action.problem}
        values={action.values}
        done={probed !== null ? t('server.ai.probed', { seconds: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 1 }).format(probed) }) : action.done}
      />
    </Card>
  )
}
