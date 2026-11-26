/**
 * The AI from the shared module ki (plan "KI-Anbieter", E61): Server › KI-Anbieter with the module's cards ("KI-Dienst",
 * "Wer KI nutzen darf", "Grenzen") and nexdiary's own card "Automatisch ausformulieren" (the operator's second bolt
 * for the morning writing); Mein Konto › KI with the module's cards ("KI", "Eigener Zugang" where each account sets up
 * its own, "Was ging hinaus") and nexdiary's card for the morning writing of the person. Every request goes through
 * nexdiary's client (its tab header, its errors with their codes).
 */
import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { aiApi, api, type AiSettings } from '../../api/client'
import { AiAccountArea, AiProviderArea, type AiRequest } from '../../vendor/nexki'
import { Card, CheckboxRow } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'

// eslint-disable-next-line react-refresh/only-export-components
export const kiRequest: AiRequest = (path, init) => api(path, { method: init?.method, body: init?.body })

/** The tasks of nexdiary by the words of its buttons, for "Was ging hinaus". */
function useTaskWords(): Record<string, string> {
  const { t } = useTranslation()
  return {
    formulate_short: t('ki.tasks.formulate'),
    formulate_long: t('ki.tasks.formulate'),
    auto_short: t('ki.tasks.auto'),
    auto_long: t('ki.tasks.auto'),
    followups: t('ki.tasks.followups'),
    summary_week: t('ki.tasks.summary'),
    summary_month: t('ki.tasks.summary'),
  }
}

/** Server › KI-Anbieter: the module's cards, then the operator's second bolt for the morning writing. */
export function AiProviderSettings() {
  const { i18n } = useTranslation()
  return (
    <AiProviderArea request={kiRequest} app="nexdiary" language={i18n.language}>
      <AutoAllowedCard />
    </AiProviderArea>
  )
}

/** "Automatisch ausformulieren": whether a person may have the day before written up in the morning without a
 * press. Off from the start; only where a service is set up. */
export function AutoAllowedCard() {
  const { t } = useTranslation()
  const [stored, setStored] = useState<AiSettings | null>(null)
  const action = useAction()
  useEffect(() => {
    let alive = true
    aiApi.settings().then((found) => alive && setStored(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!stored || stored.provider === 'none') return null
  return (
    <Card id="ai-auto" icon="Sparkles" title={t('autowrite.title')} subtitle={t('autowrite.hint')}>
      <CheckboxRow
        label={t('server.ai.autoAllowed')}
        hint={t('server.ai.autoAllowedHint')}
        checked={Boolean(stored.auto_allowed)}
        testId="ai-auto-allowed"
        onChange={(auto_allowed) => void action.run(async () => setStored(await aiApi.save({ auto_allowed })), t('server.ai.saved'))}
      />
      <Outcome problem={action.problem} done={action.done} />
    </Card>
  )
}

/** Mein Konto › KI: the module's cards, nexdiary's morning writing among them. */
export function AiAccountSettings({ children }: { children?: ReactNode }) {
  const { i18n } = useTranslation()
  const when = (iso: string) => new Date(iso).toLocaleString(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  return (
    <AiAccountArea request={kiRequest} app="nexdiary" language={i18n.language} tasks={useTaskWords()} when={when}>
      {children}
    </AiAccountArea>
  )
}
