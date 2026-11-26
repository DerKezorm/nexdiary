/**
 * "My values": every value with its two ends and a switch whether it is asked, and a field for one of one's own. The
 * pencil of a row opens a dialog to rename the value, give it other ends or a hint, move it up or down, or delete it.
 * The row itself stays quiet, and its text wraps on a phone instead of being cut off.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { diaryApi, type ValueDef } from '../../api/client'
import { Button, Buttons, Card, Checkbox, Dialog, Field, IconButton, Row, Rows } from '../../vendor/nexui'
import { Outcome, PasswordConfirm, useAction } from './kitParts'

export function ValuesCard() {
  const { t } = useTranslation()
  const [values, setValues] = useState<ValueDef[] | null>(null)
  const [name, setName] = useState('')
  const [editing, setEditing] = useState<ValueDef | null>(null)
  const action = useAction()
  const { run } = action

  useEffect(() => {
    void run(async () => setValues(await diaryApi.values()))
  }, [run])

  const switchValue = (value: ValueDef) => {
    setValues((all) => all && all.map((item) => (item.id === value.id ? { ...item, active: !item.active } : item)))
    void run(async () => {
      const changed = await diaryApi.changeValue(value.id, { active: !value.active })
      setValues((all) => all && all.map((item) => (item.id === changed.id ? changed : item)))
    }).then((worked) => worked || void diaryApi.values().then(setValues, () => undefined))
  }

  const move = (id: string, by: -1 | 1) => {
    if (!values) return
    const index = values.findIndex((item) => item.id === id)
    const order = values.map((item) => item.id)
    const target = index + by
    if (target < 0 || target >= order.length) return
    ;[order[index], order[target]] = [order[target], order[index]]
    setValues(order.map((id) => values.find((item) => item.id === id)!))
    void run(async () => setValues(await diaryApi.orderValues(order))).then((worked) => worked || void diaryApi.values().then(setValues, () => undefined))
  }


  return (
    <Card id="values" icon="SlidersHorizontal" title={t('settings.values.title')} subtitle={t('settings.values.text')}>
      {values && values.length === 0 && <p className="m-0 text-sm text-muted">{t('settings.values.none')}</p>}
      {values && values.length > 0 && (
        <Rows label={t('settings.values.title')} testId="values-list">
          {values.map((value) => (
            <Row
              key={value.id}
              name={value.unreadable ? t('settings.values.unreadable') : value.name}
              sub={value.unreadable ? undefined : t('settings.values.ends', { low: value.low, high: value.high })}
              action={
                <div className="flex flex-wrap items-center gap-3">
                  {/* Asked or not: a box to tick (plan "Einstellungen": never a switch). */}
                  <Checkbox label={t('settings.values.ask', { name: value.name })} checked={value.active} onChange={() => switchValue(value)} testId={`value-ask-${value.id}`} />
                  <Button kind="secondary" size="sm" icon="Pencil" onClick={() => setEditing(value)} aria-label={t('settings.values.edit', { name: value.name })}>
                    {t('settings.values.editShort')}
                  </Button>
                </div>
              }
            />
          ))}
        </Rows>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          const clean = name.trim()
          if (!clean || action.busy) return
          void run(async () => {
            const made = await diaryApi.addValue({ name: clean, low: t('settings.values.defaultLow'), high: t('settings.values.defaultHigh') })
            setValues((all) => [...(all ?? []), made])
            setName('')
          })
        }}
      >
        <Field
          label={t('settings.values.own')}
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder={t('settings.values.ownPlaceholder')}
          maxLength={40}
          action={
            <Button kind="secondary" icon="Plus" type="submit" disabled={!name.trim()} busy={action.busy}>
              {t('settings.values.add')}
            </Button>
          }
        />
      </form>
      <Outcome problem={action.problem} values={action.values} />
      {editing && (
        <EditValue
          value={editing}
          first={values?.[0]?.id === editing.id}
          last={values?.[values.length - 1]?.id === editing.id}
          onMove={(by) => move(editing.id, by)}
          onClose={() => setEditing(null)}
          onSaved={(changed) => {
            setValues((all) => all && all.map((item) => (item.id === changed.id ? changed : item)))
            setEditing(null)
          }}
          onDeleted={(id) => {
            setValues((all) => all && all.filter((item) => item.id !== id))
            setEditing(null)
          }}
        />
      )}
    </Card>
  )
}

function EditValue({ value, first, last, onMove, onClose, onSaved, onDeleted }: {
  value: ValueDef
  first: boolean
  last: boolean
  onMove: (by: -1 | 1) => void
  onClose: () => void
  onSaved: (value: ValueDef) => void
  onDeleted: (id: string) => void
}) {
  const { t } = useTranslation()
  const [form, setForm] = useState({ name: value.name, low: value.low, high: value.high, hint: value.hint })
  const [deleting, setDeleting] = useState(false)
  const action = useAction()
  if (deleting)
    return (
      <PasswordConfirm
        title={t('settings.values.deleteTitle')}
        text={t('settings.values.deleteText', { name: value.name })}
        confirm={t('settings.values.delete')}
        icon="Trash2"
        danger
        onCancel={() => setDeleting(false)}
        onConfirm={async () => {
          await diaryApi.deleteValue(value.id)
          onDeleted(value.id)
        }}
      />
    )
  return (
    <Dialog title={t('settings.values.editTitle')} onClose={onClose} closeLabel={t('common.close')}>
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          void action.run(async () => onSaved(await diaryApi.changeValue(value.id, form)))
        }}
      >
        <Field label={t('settings.values.name')} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} maxLength={40} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('settings.values.low')} value={form.low} onChange={(event) => setForm({ ...form, low: event.target.value })} maxLength={30} />
          <Field label={t('settings.values.high')} value={form.high} onChange={(event) => setForm({ ...form, high: event.target.value })} maxLength={30} />
        </div>
        <Field label={t('settings.values.hint')} value={form.hint} onChange={(event) => setForm({ ...form, hint: event.target.value })} placeholder={t('settings.values.hintPlaceholder')} maxLength={80} />
        <div className="flex flex-wrap gap-2">
          <IconButton icon="ArrowUp" disabled={first} onClick={() => onMove(-1)} aria-label={t('settings.values.moveUp')} />
          <IconButton icon="ArrowDown" disabled={last} onClick={() => onMove(1)} aria-label={t('settings.values.moveDown')} />
        </div>
        <Outcome problem={action.problem} values={action.values} />
        <div className="flex flex-wrap justify-between gap-2 pt-1">
          <Button kind="danger" icon="Trash2" onClick={() => setDeleting(true)}>
            {t('settings.values.delete')}
          </Button>
          <Buttons>
            <Button kind="secondary" icon="X" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!form.name.trim()}>
              {t('common.save')}
            </Button>
          </Buttons>
        </div>
      </form>
    </Dialog>
  )
}
