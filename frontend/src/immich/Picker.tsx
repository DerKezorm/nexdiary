/**
 * "Aus Immich" in nexdiary (the shared module immich): the module's dialog, for a day (`target.date`), a note
 * (`target.note`) or a picture in the text (`target.text`). `single` where one photo is wanted (a cover, a note's photo,
 * a picture in the text), else several, in the order they were tapped (decision 4). The timeline has "Zu diesem Tag"
 * for the day the photo is for (immich 0.1.3, B36); a photo larger than an upload comes as Immich's large picture and
 * its tile says so (B37). The dialog stays open ("Übernehmen"
 * busy) while the server copies the chosen photos one after the other; what came goes to `onTaken`, what was refused is
 * said through `onRefused` in nexdiary's words (too many photos on the day, the storage full, the day locked) or the
 * module's (Immich's own refusals).
 */
import { useTranslation } from 'react-i18next'

import type { ImmichTarget, Photo } from '../api/client'
import { errorText } from '../lib/errors'
import { useAuth } from '../state/auth'
import { IMMICH_TEXTS, ImmichPicker, problemText, useImmichTexts } from '../vendor/neximmich'
import { immichRequest, takeFromImmich, useImmich, type ImmichRefusal } from './api'

type Props = {
  target: ImmichTarget
  single?: boolean
  onTaken: (photos: Photo[]) => void
  onRefused?: (text: string) => void
  onClose: () => void
}

/** A refusal in words: the module's for its own codes, nexdiary's for the way of an upload. */
function refusalText(refusal: Pick<ImmichRefusal, 'code' | 'values'>, texts: ReturnType<typeof useImmichTexts>): string {
  if (refusal.code in IMMICH_TEXTS.de.errors) return problemText(texts.texts, { code: refusal.code, values: refusal.values }, texts.code)
  return errorText(refusal.code, refusal.values)
}

/** The words of a refusal where a page takes one photo itself (a suggestion of Immich). */
// eslint-disable-next-line react-refresh/only-export-components
export function useImmichProblemText(): (problem: { code: string; values: Record<string, unknown> }) => string {
  const { i18n } = useTranslation()
  const texts = useImmichTexts(i18n.language)
  return (problem) => refusalText(problem, texts)
}

// eslint-disable-next-line react-refresh/only-export-components
export function useRefusalText(): (refused: ImmichRefusal[]) => string | null {
  const { t, i18n } = useTranslation()
  const texts = useImmichTexts(i18n.language)
  return (refused) => {
    if (refused.length === 0) return null
    const [first] = refused
    const reason = refusalText(first, texts)
    return refused.length === 1 ? t('immich.refused', { name: first.asset.name, reason }) : t('immich.refusedMore', { count: refused.length, name: first.asset.name, reason })
  }
}

export function DiaryImmichPicker({ target, single = false, onTaken, onRefused, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const immich = useImmich()
  const words = useRefusalText()
  if (!immich || immich.state !== 'connected') return null
  return (
    <ImmichPicker
      request={immichRequest}
      info={immich.picker}
      app="nexdiary"
      language={i18n.language}
      copies={t(target.note ? 'immich.copiesNote' : target.text ? 'immich.copiesText' : 'immich.copies')}
      single={single}
      zone={me?.profile.timezone || undefined}
      day={target.date}
      onPick={async (assets) => {
        const { taken, refused } = await takeFromImmich(assets, target)
        if (taken.length) onTaken(taken)
        const said = words(refused)
        if (said) onRefused?.(said)
      }}
      onClose={onClose}
    />
  )
}
