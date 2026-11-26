/**
 * "Vorlagen", the card under My account, Writing: fixed headings for a page, each with a question as a hint. The AI fills
 * them when it writes a page up (only what the notes say, the rest stays empty); when writing by hand they stand in the
 * text. One of them can be the default.
 *
 * The list is kept whole on the server (sealed like the diary) and replaced as a whole, onto the revision it was read at:
 * a list changed on another device meanwhile is refused, read again, and said so (`templates_changed`), never
 * overwritten unseen. Two examples are offered while there is no template; taking one copies it.
 */
import { LayoutTemplate } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { ApiError, templatesApi, type Template, type TemplateIn, type TemplateSection, type TemplateSet } from '../../api/client'
import { Box, Button, Buttons, Card, Dialog, Field, IconButton, Row, Rows, SelectField } from '../../vendor/nexui'
import { Outcome, PasswordConfirm, useAction } from './kitParts'

/** At most as the server takes. */
const MAX_SECTIONS = 12
const NAME_MAX = 60
const HEADING_MAX = 120
const QUESTION_MAX = 300
/** The examples: their texts are in the language files as `settings.templates.<name>`. */
const EXAMPLES = ['review', 'work'] as const

const NONE = ''

export function TemplatesCard() {
  const { t } = useTranslation()
  const [set, setSet] = useState<TemplateSet | null>(null)
  const [editing, setEditing] = useState<Template | 'new' | null>(null)
  const action = useAction()
  const { run } = action

  useEffect(() => {
    void run(async () => setSet(await templatesApi.get()))
  }, [run])

  /** Saves the whole list onto the revision that was read. A list changed elsewhere meanwhile is read again (and the
   * refusal is shown); everything else is left to the caller's own feedback. */
  const persist = useCallback(
    async (templates: TemplateIn[], defaultId: string | null): Promise<TemplateSet> => {
      const revision = set?.revision ?? -1
      try {
        const saved = await templatesApi.save(templates, defaultId, revision)
        setSet(saved)
        return saved
      } catch (error) {
        if (error instanceof ApiError && (error.code === 'templates_changed' || error.code === 'template_unknown')) {
          await templatesApi.get().then(setSet, () => undefined)
        }
        throw error
      }
    },
    [set],
  )

  if (!set) return <Card id="templates" icon={LayoutTemplate} title={t('settings.templates.title')} subtitle={t('settings.templates.text')}><Outcome problem={action.problem} values={action.values} /></Card>

  const stored = (): TemplateIn[] => set.templates.map((template) => ({ id: template.id, name: template.name, sections: template.sections }))
  const take = (name: (typeof EXAMPLES)[number]) =>
    run(async () => {
      const sections: TemplateSection[] = [1, 2, 3, 4].map((number) => ({
        heading: t(`settings.templates.${name}.heading${number}`),
        question: t(`settings.templates.${name}.question${number}`),
      }))
      await persist([...stored(), { name: t(`settings.templates.${name}.name`), sections }], set.default)
    })
  const changeDefault = (id: string) => run(async () => void (await persist(stored(), id === NONE ? null : id)))

  return (
    <Card id="templates" icon={LayoutTemplate} title={t('settings.templates.title')} subtitle={t('settings.templates.text')}>
      {set.templates.length === 0 ? (
        <>
          <p className="m-0 text-sm text-muted">{t('settings.templates.none')}</p>
          <Box title={t('settings.templates.examples')} hint={t('settings.templates.examplesText')} testId="templates-examples">
            <Rows label={t('settings.templates.examples')}>
              {EXAMPLES.map((name) => (
                <Row
                  key={name}
                  name={t(`settings.templates.${name}.name`)}
                  sub={[1, 2, 3, 4].map((number) => t(`settings.templates.${name}.heading${number}`)).join(', ')}
                  action={
                    <Button kind="secondary" size="sm" icon="Plus" busy={action.busy} aria-label={t('settings.templates.useExample', { name: t(`settings.templates.${name}.name`) })} onClick={() => void take(name)}>
                      {t('settings.templates.use')}
                    </Button>
                  }
                />
              ))}
            </Rows>
          </Box>
        </>
      ) : (
        <Rows label={t('settings.templates.title')} testId="templates-list">
          {set.templates.map((template) => (
            <Row
              key={template.id}
              name={template.name}
              sub={t('settings.templates.sections', { count: template.sections.length })}
              action={
                <Button kind="secondary" size="sm" icon="Pencil" onClick={() => setEditing(template)} aria-label={t('settings.templates.edit', { name: template.name })}>
                  {t('settings.values.editShort')}
                </Button>
              }
            />
          ))}
        </Rows>
      )}
      <div>
        <Button kind="secondary" icon="Plus" onClick={() => setEditing('new')} disabled={set.templates.length >= 20}>
          {t('settings.templates.new')}
        </Button>
      </div>
      {set.templates.length > 0 && (
        <div className="max-w-sm">
          <SelectField
            label={t('settings.templates.default')}
            value={set.default ?? NONE}
            options={[{ value: NONE, label: t('settings.templates.defaultNone') }, ...set.templates.map((template) => ({ value: template.id, label: template.name }))]}
            onChange={(event) => void changeDefault(event.target.value)}
            hints={[t('settings.templates.defaultHint')]}
          />
        </div>
      )}
      <Outcome problem={action.problem} values={action.values} />
      {editing && (
        <EditTemplate
          template={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSave={async (draft) => {
            // A template that is gone elsewhere is sent with its id all the same: the server says so (`template_unknown`).
            const known = stored().some((entry) => entry.id === draft.id)
            const list = known ? stored().map((entry) => (entry.id === draft.id ? draft : entry)) : [...stored(), draft]
            await persist(list, set.default)
            setEditing(null)
          }}
          onDelete={async (id) => {
            const list = stored().filter((entry) => entry.id !== id)
            await persist(list, set.default === id ? null : set.default)
            setEditing(null)
          }}
        />
      )}
    </Card>
  )
}

/** A section while it is edited: the key keeps its fields together when sections move. */
type Draft = TemplateSection & { key: number }

function EditTemplate({ template, onClose, onSave, onDelete }: {
  template: Template | null
  onClose: () => void
  onSave: (draft: TemplateIn) => Promise<void>
  onDelete: (id: string) => Promise<void>
}) {
  const { t } = useTranslation()
  const keys = useRef(0)
  const next = () => ++keys.current
  const [name, setName] = useState(template?.name ?? '')
  const [sections, setSections] = useState<Draft[]>(() => (template ? template.sections.map((section) => ({ ...section, key: next() })) : [{ heading: '', question: '', key: next() }]))
  const [deleting, setDeleting] = useState(false)
  const action = useAction()

  const change = (key: number, part: Partial<TemplateSection>) => setSections((all) => all.map((section) => (section.key === key ? { ...section, ...part } : section)))
  const move = (index: number, by: -1 | 1) =>
    setSections((all) => {
      const target = index + by
      if (target < 0 || target >= all.length) return all
      const out = [...all]
      ;[out[index], out[target]] = [out[target], out[index]]
      return out
    })

  if (deleting && template)
    return (
      <PasswordConfirm
        title={t('settings.templates.deleteTitle')}
        text={t('settings.templates.deleteText', { name: template.name })}
        confirm={t('settings.templates.delete')}
        icon="Trash2"
        danger
        onCancel={() => setDeleting(false)}
        onConfirm={() => onDelete(template.id)}
      />
    )

  const ready = name.trim() !== '' && sections.length > 0 && sections.every((section) => section.heading.trim() !== '')
  return (
    <Dialog title={template ? t('settings.templates.editTitle') : t('settings.templates.newTitle')} onClose={onClose} closeLabel={t('common.close')} wide>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (!ready) return
          void action.run(() =>
            onSave({
              ...(template ? { id: template.id } : {}),
              name: name.trim(),
              sections: sections.map((section) => ({ heading: section.heading.trim(), question: section.question.trim() })),
            }),
          )
        }}
      >
        <Field label={t('settings.templates.name')} value={name} onChange={(event) => setName(event.target.value)} placeholder={t('settings.templates.namePlaceholder')} maxLength={NAME_MAX} autoFocus />
        <h3 className="m-0 text-sm font-semibold">{t('settings.templates.sectionsTitle')}</h3>
        <ol className="m-0 flex list-none flex-col gap-3 p-0">
          {sections.map((section, index) => {
            const number = index + 1
            return (
              <li key={section.key} aria-label={t('settings.templates.sectionNumber', { number })}>
                <Box
                  title={t('settings.templates.sectionNumber', { number })}
                  badge={
                    <span className="flex gap-1">
                      <IconButton icon="ArrowUp" disabled={index === 0} onClick={() => move(index, -1)} aria-label={t('settings.templates.moveUp', { number })} />
                      <IconButton icon="ArrowDown" disabled={index === sections.length - 1} onClick={() => move(index, 1)} aria-label={t('settings.templates.moveDown', { number })} />
                    </span>
                  }
                  actions={
                    <Button kind="danger" size="sm" icon="Trash2" disabled={sections.length <= 1} onClick={() => setSections((all) => all.filter((item) => item.key !== section.key))} aria-label={t('settings.templates.removeSection', { number })}>
                      {t('settings.prompts.remove')}
                    </Button>
                  }
                >
                  <Field label={t('settings.templates.heading')} value={section.heading} onChange={(event) => change(section.key, { heading: event.target.value })} placeholder={t('settings.templates.headingPlaceholder')} maxLength={HEADING_MAX} />
                  <Field label={t('settings.templates.question')} value={section.question} onChange={(event) => change(section.key, { question: event.target.value })} placeholder={t('settings.templates.questionPlaceholder')} maxLength={QUESTION_MAX} />
                </Box>
              </li>
            )
          })}
        </ol>
        <div>
          <Button kind="secondary" icon="Plus" disabled={sections.length >= MAX_SECTIONS} onClick={() => setSections((all) => [...all, { heading: '', question: '', key: next() }])}>
            {t('settings.templates.addSection')}
          </Button>
        </div>
        <Outcome problem={action.problem} values={action.values} />
        <div className="flex flex-wrap justify-between gap-2 pt-1">
          {template ? (
            <Button kind="danger" icon="Trash2" onClick={() => setDeleting(true)}>
              {t('settings.templates.delete')}
            </Button>
          ) : (
            <span />
          )}
          <Buttons>
            <Button kind="secondary" icon="X" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!ready}>
              {t('common.save')}
            </Button>
          </Buttons>
        </div>
      </form>
    </Dialog>
  )
}
