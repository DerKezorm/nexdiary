/**
 * Two small pieces the settings cards share, built only from the ui kit (plan "Einstellungen": no building blocks of
 * nexdiary's own in the settings): the line under a card (`Outcome`, a kit `Notice`), and the question with the own
 * password (`PasswordConfirm`, the kit's `ConfirmDialog` with a `Field`). The state of a change stays `useAction`
 * (`ui.tsx`, logic only, no look).
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { errorText } from '../../lib/errors'
import { ConfirmDialog, Field, Notice, type IconLike } from '../../vendor/nexui'
import { useAction } from './ui'

// eslint-disable-next-line react-refresh/only-export-components
export { useAction }

/** What went wrong, or that it worked; nothing while there is nothing to say. */
export function Outcome({ problem, done = null, values }: { problem: string | null; done?: string | null; values?: Record<string, unknown> }) {
  if (!problem && !done) return null
  return (
    <div aria-live="polite" className="flex flex-col gap-2">
      {problem && <Notice tone="danger">{errorText(problem, values)}</Notice>}
      {done && <Notice tone="ok">{done}</Notice>}
    </div>
  )
}

/** "Really?" with the own password where the server asks for it again (an account from a provider has none). */
export function PasswordConfirm({ title, text, confirm, icon, danger = false, password = false, onCancel, onConfirm, testId }: {
  title: string
  text: string
  confirm: string
  icon: IconLike
  danger?: boolean
  password?: boolean
  onCancel: () => void
  onConfirm: (password: string) => Promise<void>
  testId?: string
}) {
  const { t } = useTranslation()
  const [value, setValue] = useState('')
  const { busy, problem, values, run } = useAction()
  return (
    <ConfirmDialog
      title={title}
      text={text}
      confirm={{ label: confirm, kind: danger ? 'danger' : 'primary', icon }}
      cancel={t('common.cancel')}
      closeLabel={t('common.close')}
      busy={busy}
      confirmDisabled={password && !value}
      error={problem ? errorText(problem, values) : undefined}
      onCancel={onCancel}
      onConfirm={() => void run(() => onConfirm(value))}
      testId={testId}
    >
      {password && <Field label={t('account.currentPassword')} type="password" value={value} onChange={(event) => setValue(event.target.value)} autoComplete="current-password" autoFocus />}
    </ConfirmDialog>
  )
}
