/**
 * "„5. Oktober 2026“ teilen": the dialog of the shared module teilen (`vendor/nexteilen`, since 0.14.0), the same in
 * every nex app. Every account of the server as a picture to tap, who sees the day below it; per person the switches
 * "Werte" and "Notizen" (text, photos and attachments always go with the day). Every tap goes to the server at once;
 * the server decides who may be chosen and what goes out, this only asks. No invitations here: new people come from
 * the operator (Settings › Server › Accounts).
 */
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { ShareDialog as ModuleShareDialog, type ShareRequest, type Sharing } from '../vendor/nexteilen'

/** The id of a day in the module's routes: the owner and the date (`3-2026-10-05`). */
function dayShareId(owner: number, date: string): string {
  return `${owner}-${date}`
}

/** The date as the server names the day in the dialog's title and in the mail ("5. Oktober 2026"). */
function dayName(date: string, language: string): string {
  const [year, month, day] = date.split('-').map(Number)
  return new Intl.DateTimeFormat(language, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(year ?? 2000, (month ?? 1) - 1, day ?? 1)))
}

export function ShareDialog({
  owner,
  date,
  coverFromNotes = false,
  onClose,
  onChange,
}: {
  /** The id of the signed-in person, whose day it is. */
  owner: number
  date: string
  /** The cover is a photo from the notes: it is shown with the day all the same. */
  coverFromNotes?: boolean
  onClose: () => void
  /** After every change the server took: who sees the day now. */
  onChange?: (sharing: Sharing) => void
}) {
  const { t, i18n } = useTranslation()
  const request = useCallback<ShareRequest>((path, init) => api(path, { method: init?.method, query: init?.query, body: init?.body }), [])
  const hint = coverFromNotes ? `${t('share.hint')} ${t('share.coverFromNotes')}` : t('share.hint')
  return (
    <ModuleShareDialog
      kind="day"
      id={dayShareId(owner, date)}
      name={dayName(date, i18n.language)}
      hint={hint}
      request={request}
      base="/api/sharing"
      accountsHref="/settings/accounts"
      language={i18n.language}
      onClose={onClose}
      onChange={onChange}
    />
  )
}
