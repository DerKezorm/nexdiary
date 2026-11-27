/**
 * Settings (plan "Einstellungen") in the frame of the ui kit: `SettingsLayout` with `SettingsNav` (the account at the
 * top, "Mein Konto", "Server" for the operator, "Über nexdiary" set apart at the end) and one `SettingsPage` per area:
 * its title, one line, then only cards. Each area has its own address (`/settings/<slug>`, `settings/areas.ts`).
 * `/settings` alone is the list on a phone and the profile beside the navigation on a wider page. An area someone may
 * not open, or an address of before (`/einstellungen/…`, `/konto?tab=…`, `/ueber`), leads on with the address
 * replaced, so the navigation always marks where one is.
 */
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useParams } from 'react-router-dom'

import { Avatar } from '../components/Avatar'
import { useAuth } from '../state/auth'
import { areaText, languageOf, NEXUI_TEXTS, NexuiLanguage, SettingsLayout, SettingsNav, SettingsPage as AreaPage, type GeneralPart, type SettingsGroup } from '../vendor/nexui'
import { ABOUT_AREA, areaPath, areasFor, findArea, formerAccountAddress, formerSettingsAddress, GROUPS, resolveArea, type Area } from './settings/areas'
import { AreaContent } from './settings/SettingsAreas'

const APP = 'nexdiary'

/** The cards of Server › General in their order (ui 1.1.3, U-3): the line under the title names exactly these.
 * "Andere nex-Apps" and "Schnittstellen" stand under Server › Connections (E67). */
const GENERAL_PARTS: readonly GeneralPart[] = ['limits', 'features', 'webPush', 'languages']

export function SettingsPage() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const { area: asked } = useParams()
  const { search, hash } = useLocation()
  if (!me) return null
  const where = resolveArea(asked, me.role, search, hash)
  if ('redirect' in where) return <Navigate to={where.redirect} replace />
  const area = findArea(where.area)
  if (!area) return null
  const things = t('settings.things')
  const thingsDative = t('settings.thingsDative')
  const kit = NEXUI_TEXTS[languageOf(i18n.language)]
  const words = (info: Area) => {
    const shared = info.own ? null : areaText(kit, info.slug, { app: APP, things, thingsDative })
    const title = shared?.title || t(`settings.areas.${info.key ?? info.slug}.title`)
    const text = shared?.text || t(`settings.areas.${info.key ?? info.slug}.text`)
    return { title, text }
  }
  const areas = areasFor(me.role)
  const groups: SettingsGroup[] = GROUPS.map((group) => ({
    id: group,
    areas: areas
      .filter((entry) => entry.group === group)
      .map((entry) => ({ slug: entry.slug, icon: entry.icon, href: areaPath(entry.slug), title: entry.own ? words(entry).title : undefined })),
  }))
  const shown = me.display_name || me.name
  // The kit has only the title of "KI-Anbieter": its line is nexdiary's.
  const own = area.own || area.slug === 'ai-provider' ? words(area) : null
  return (
    <div className="page pt-8 pb-28 lg:pb-12">
      <NexuiLanguage language={i18n.language}>
        <SettingsLayout
          list={asked === undefined}
          back="/settings"
          link={Link}
          nav={
            <SettingsNav
              app={APP}
              things={things}
              thingsDative={thingsDative}
              groups={groups}
              about={{ href: areaPath(ABOUT_AREA.slug), slug: ABOUT_AREA.slug }}
              current={area.slug}
              account={{ name: shown, role: t(`me.role.${me.role}`), picture: <Avatar person={me} size={40} /> }}
              link={Link}
            />
          }
        >
          <AreaPage slug={area.slug} app={APP} things={things} thingsDative={thingsDative} title={own?.title} subtitle={own?.text} parts={area.slug === 'general' ? GENERAL_PARTS : undefined}>
            <AreaContent key={area.slug} area={area.slug} />
          </AreaPage>
        </SettingsLayout>
      </NexuiLanguage>
    </div>
  )
}

/** `/konto` of before: the server sent people there (a new sign-in, the way back from a provider). */
export function FormerAccountAddress() {
  const { search } = useLocation()
  return <Navigate to={formerAccountAddress(search)} replace />
}

/** `/einstellungen` and `/einstellungen/<slug>` of 0.12.0: the same area under its English slug. */
export function FormerSettingsAddress() {
  const { area } = useParams()
  const { search } = useLocation()
  return <Navigate to={formerSettingsAddress(area, search)} replace />
}

/** `/ueber` of before: "Über nexdiary" is an area of the settings. */
export function FormerAboutAddress() {
  return <Navigate to={areaPath('about')} replace />
}
