/**
 * Server › General, the fifth card: "Sprachen" of the shared module sprachen (`vendor/nexsprachen`): the built-in
 * languages, the operator's files with removing, the template (made on the page from nexdiary's English texts, as in
 * nexnotes) and uploading by code. After a change the language menus ask the server again (`own.forget`).
 */
import { useTranslation } from 'react-i18next'

import { ENGLISH, own } from '../../i18n'
import { LanguagesCard } from '../../vendor/nexsprachen/LanguagesCard'

export function LanguagesArea() {
  const { i18n } = useTranslation()
  return <LanguagesCard app="nexdiary" base="/api/locales" template={ENGLISH} onChange={own.forget} language={i18n.language} />
}
