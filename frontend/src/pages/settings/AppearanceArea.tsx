/**
 * My account › Appearance (plan "Einstellungen", Darstellung): first "Aussehen" of the account module (light, dark or
 * as the system; kept with the account on every device, E5), then nexdiary's own cards: the themes, where a phone
 * starts, the layout of "Today", the layout of the journal.
 */
import { authApi } from '../../api/client'
import { applyMode } from '../../lib/theme'
import { useAuth } from '../../state/auth'
import { AppearanceCard } from '../../vendor/nexkonten/AccountCards'
import { JournalCard, LayoutCard, LooksCard, PhoneCard } from './PersonalCards'

export function AppearanceArea() {
  const { me, setMe } = useAuth()
  if (!me) return null
  return (
    <>
      <AppearanceCard
        theme={me.profile.mode}
        onChange={(theme) => {
          applyMode(theme)
          setMe({ ...me, profile: { ...me.profile, mode: theme } })
          void authApi.theme(theme).catch(() => authApi.me().then(setMe, () => undefined))
        }}
      />
      <LooksCard />
      <PhoneCard />
      <LayoutCard />
      <JournalCard />
    </>
  )
}
