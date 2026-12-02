/**
 * The cards of the module immich in nexdiary's settings: "Immich" under Mein Konto › Verbindungen (after the other nex
 * apps), with nexdiary's own sentences (photos only, for days, notes and the text, B20), and below it, once connected,
 * "Fotos des Tages vorschlagen" (nexdiary's own, kept in the profile); "Immich" under Server › Verbindungen (after
 * "Andere nex-Apps"). A change of the person's card reaches every "Aus Immich" of the page at once.
 */
import { Images } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { authApi } from '../api/client'
import { useAuth } from '../state/auth'
import { Card, CheckboxRow } from '../vendor/nexui'
import { ImmichCard, ImmichOperatorCard } from '../vendor/neximmich'
import { immichRequest, keepImmich, useImmich } from './api'

export function ImmichAccountCard() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  return (
    <>
      <ImmichCard
        app="nexdiary"
        subtitle={t('immich.subtitle')}
        how={t('immich.how')}
        request={immichRequest}
        language={i18n.language}
        operator={me?.role === 'operator'}
        onChange={keepImmich}
      />
      <SuggestCard />
    </>
  )
}

/** "Fotos des Tages vorschlagen": on "Today" and where a cover is chosen; only while Immich is connected. */
function SuggestCard() {
  const { t } = useTranslation()
  const { me, setMe } = useAuth()
  const immich = useImmich()
  if (!me || immich?.state !== 'connected') return null
  const on = me.profile.immich_suggest !== false
  const change = async (next: boolean) => {
    const profile = await authApi.preferences({ immich_suggest: next })
    setMe({ ...me, profile })
  }
  return (
    <Card id="immich-suggest" icon={Images} title={t('immich.suggestTitle')}>
      <CheckboxRow label={t('immich.suggest')} hint={t('immich.suggestHint')} checked={on} onChange={(next: boolean) => void change(next)} testId="immich-suggest" />
    </Card>
  )
}

export function ImmichServerCard() {
  const { i18n } = useTranslation()
  return <ImmichOperatorCard request={immichRequest} language={i18n.language} />
}
