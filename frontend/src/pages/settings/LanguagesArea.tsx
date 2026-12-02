/**
 * Server › General, the fifth card: "Sprachen" of the shared module sprachen (`vendor/nexsprachen`): the built-in
 * languages, the operator's files with removing, the template (made on the page from nexdiary's English texts with the
 * words of every module under `_module`, `i18n/template.ts`, sprachen 1.1.0, as in nexnotes) and uploading by code. After a change the language menus ask the server again (`own.forget`).
 *
 * The card asks the server through nexdiary's own way, which names its tab (`X-Nexdiary-Client`): the server refuses
 * a change without it (`client_required`), as for every change of the settings.
 */
import { useTranslation } from 'react-i18next'

import { tabId } from '../../api/client'
import { own } from '../../i18n'
import { TEMPLATE } from '../../i18n/template'
import { LanguagesCard } from '../../vendor/nexsprachen/LanguagesCard'
import type { Fetcher } from '../../vendor/nexsprachen/sprachen'

/** nexdiary's way to the server for the card: its cookies and the name of its tab. */
const sprachenFetch: Fetcher = (path, init) => {
  const headers = new Headers(init.headers)
  headers.set('X-Nexdiary-Client', tabId())
  return fetch(path, { credentials: 'same-origin', ...init, headers })
}

export function LanguagesArea() {
  const { i18n } = useTranslation()
  return <LanguagesCard app="nexdiary" base="/api/locales" template={TEMPLATE} onChange={own.forget} language={i18n.language} fetcher={sprachenFetch} />
}
