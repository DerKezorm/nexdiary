/**
 * "Schreibimpulse", the card under My account, Writing: questions on or off, the six groups each on or off,
 * and questions of one's own. Kept with the account (sealed on the server like the diary), so every device asks the
 * same; the question of the day on "Today" and the questions while writing come from here.
 *
 * Every change is a single one (this group on, that question gone), made by the server on what stands there: a tab
 * open since the morning never puts back what another tab changed meanwhile. The card shows what the server answers.
 */
import { MessageCircleQuestion } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { promptsApi, type PromptChoice } from '../../api/client'
import { Box, Button, Card, CheckboxRow, Field, Row, Rows } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'

export function PromptsCard() {
  const { t } = useTranslation()
  const [choice, setChoice] = useState<PromptChoice | null>(null)
  const [own, setOwn] = useState('')
  const action = useAction()
  useEffect(() => {
    let alive = true
    promptsApi.choice().then((found) => alive && setChoice(found), () => undefined)
    return () => {
      alive = false
    }
  }, [])
  if (!choice) return null

  /** Shows the change at once; the server's answer (the whole choice as it stands now) replaces it, a refusal puts
   * the card back. */
  const change = (shown: PromptChoice, send: () => Promise<PromptChoice>) => {
    const before = choice
    setChoice(shown)
    void action.run(async () => setChoice(await send())).then((worked) => worked || setChoice(before))
  }
  const toggleSet = (id: string, on: boolean) =>
    change({ ...choice, sets: choice.sets.map((entry) => (entry.id === id ? { ...entry, on } : entry)) }, () => promptsApi.switchSet(id, on))

  return (
    <Card id="prompts" icon={MessageCircleQuestion} title={t('settings.prompts.title')} subtitle={t('settings.prompts.text')}>
      <CheckboxRow label={t('settings.prompts.show')} hint={t('settings.prompts.showHint')} checked={choice.on} onChange={(on) => change({ ...choice, on }, () => promptsApi.switch(on))} testId="prompts-show" />
      {choice.on && (
        <>
          <Box title={t('settings.prompts.which')} hint={t('settings.prompts.whichText')} testId="prompts-sets">
            <div className="flex flex-col gap-2">
              {choice.sets.map((entry) => (
                <CheckboxRow
                  key={entry.id}
                  label={entry.name}
                  hint={t('settings.prompts.more', { first: entry.questions[0], count: entry.questions.length - 1 })}
                  checked={entry.on}
                  onChange={(on) => toggleSet(entry.id, on)}
                  testId={`prompts-set-${entry.id}`}
                />
              ))}
            </div>
          </Box>
          <Box title={t('settings.prompts.own')} hint={t('settings.prompts.ownText')} testId="prompts-own">
            {choice.own.length > 0 && (
              <Rows label={t('settings.prompts.own')}>
                {choice.own.map((question) => (
                  <Row
                    key={question.id}
                    name={question.text}
                    action={
                      <Button
                        kind="danger"
                        size="sm"
                        icon="Trash2"
                        onClick={() => change({ ...choice, own: choice.own.filter((item) => item.id !== question.id) }, () => promptsApi.removeOwn(question.id))}
                        aria-label={`${t('settings.prompts.remove')}: ${question.text}`}
                      >
                        {t('settings.prompts.remove')}
                      </Button>
                    }
                  />
                ))}
              </Rows>
            )}
            <form
              onSubmit={(event) => {
                event.preventDefault()
                const question = own.trim()
                if (question) change({ ...choice, own: [...choice.own, { id: `new-${question}`, text: question }] }, () => promptsApi.addOwn(question))
                setOwn('')
              }}
            >
              <Field
                label={t('settings.prompts.new')}
                value={own}
                onChange={(event) => setOwn(event.target.value)}
                placeholder={t('settings.prompts.newPlaceholder')}
                maxLength={300}
                action={
                  <Button kind="secondary" icon="Plus" type="submit">
                    {t('settings.prompts.add')}
                  </Button>
                }
              />
            </form>
          </Box>
        </>
      )}
      <Outcome problem={action.problem} values={action.values} />
    </Card>
  )
}
