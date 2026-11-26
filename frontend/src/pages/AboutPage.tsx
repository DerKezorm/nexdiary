/**
 * About nexdiary, the ui kit's `AboutPage` (plan "Einstellungen", "Über"): version with "What's new", licence, where it
 * comes from, whether a newer one is out, and what it is built with (the fonts below the parts). An area of the
 * settings (`/settings/about`, last in the navigation, for every account); the old addresses `/ueber` and
 * `/einstellungen/ueber` lead there.
 *
 * The card "Aktualisierungen" comes from the shared module updates (`vendor/nexupdates`, plan "Update-Prüfung"): only
 * an operator sees it, switches the daily check and asks now; a member sees the own version and nothing of the check
 * (U15). The card says what goes out: the question to GitHub, and what else nexdiary calls by itself.
 */
import { useTranslation } from 'react-i18next'

import { tabId } from '../api/client'
import { useWhatsNew } from '../lib/whatsNew'
import { useAuth } from '../state/auth'
import { AboutPage, Notice, type BuiltWith } from '../vendor/nexui'
import { useUpdates, useUpdatesTexts, whatGoesOut, type Fetcher } from '../vendor/nexupdates/updates'

const PARTS: BuiltWith[] = [
  { name: 'FastAPI', url: 'https://fastapi.tiangolo.com', licence: 'MIT' },
  { name: 'SQLAlchemy', url: 'https://www.sqlalchemy.org', licence: 'MIT' },
  { name: 'SQLite', url: 'https://sqlite.org', licence: 'Public Domain' },
  { name: 'cryptography', url: 'https://cryptography.io', licence: 'Apache-2.0' },
  { name: 'Pillow', url: 'https://python-pillow.org', licence: 'MIT-CMU' },
  { name: 'React', url: 'https://react.dev', licence: 'MIT' },
  { name: 'Milkdown', url: 'https://milkdown.dev', licence: 'MIT' },
  { name: 'Vite', url: 'https://vite.dev', licence: 'MIT' },
  { name: 'Tailwind CSS', url: 'https://tailwindcss.com', licence: 'MIT' },
  { name: 'Lucide', url: 'https://lucide.dev', licence: 'ISC' },
  { name: 'i18next', url: 'https://www.i18next.com', licence: 'MIT' },
]

const FONTS = ['Fraunces', 'Lora', 'Nunito']

/** nexdiary's way to the server for the module: its cookies and the name of its tab (changes are refused without). */
const updatesFetch: Fetcher = (path, init) => {
  const headers = new Headers(init.headers)
  headers.set('X-Nexdiary-Client', tabId())
  return fetch(path, { credentials: 'same-origin', ...init, headers })
}

export function AboutArea() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const { entry } = useWhatsNew(me?.version, i18n.language)
  const texts = useUpdatesTexts(i18n.language)
  const { about, updates, showUpdates, onDaily, onCheck, checking, problem } = useUpdates({
    fetcher: updatesFetch,
    base: '/api/about',
    operator: me?.role === 'operator',
    language: i18n.language,
    when: (iso) => new Date(iso).toLocaleString(i18n.language, { dateStyle: 'long', timeStyle: 'short' }),
  })
  const others = [t('about.updates.othersPush'), t('about.updates.othersAutowrite')]

  if (!about) return problem ? <Notice tone="danger">{problem}</Notice> : null
  return (
    <AboutPage
      app="nexdiary"
      logo="/logo.svg?v=2"
      tagline={t('about.subtitle')}
      version={about.version}
      licence={{ name: about.license, href: 'https://www.gnu.org/licenses/agpl-3.0.html' }}
      source={about.repo_url}
      releases={about.releases_url}
      project={about.project_url || null}
      whatsNew={entry}
      updates={updates}
      showUpdates={showUpdates}
      operator={me?.role === 'operator'}
      onDaily={onDaily}
      onCheck={onCheck}
      checking={checking}
      builtWith={PARTS}
      builtWithMore={
        <div data-testid="about-fonts">
          <h3 className="m-0 pt-1 text-sm leading-5 font-semibold text-[var(--nexui-text)]">{t('about.fonts')}</h3>
          <p className="m-0 text-xs leading-relaxed text-[var(--nexui-text-muted)]">{t('about.fontsText')}</p>
          <p className="m-0 text-sm">{FONTS.map((font) => `${font} (OFL-1.1)`).join(', ')}</p>
        </div>
      }
      problem={problem}
      texts={{ updatesWhatGoesOut: whatGoesOut(texts, 'nexdiary', undefined, others) }}
    />
  )
}
