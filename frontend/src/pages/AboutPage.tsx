/**
 * About nexdiary, the ui kit's `AboutPage` (plan "Einstellungen", "Über"): version with "What's new", licence, where it
 * comes from, whether a newer one is out, and what it is built with (the fonts below the parts). An area of the
 * settings (`/settings/about`, last in the navigation, for every account); the old addresses `/ueber` and
 * `/einstellungen/ueber` lead there.
 *
 * The switch for the daily check stands here, where its answer shows, and the page says what goes out: the question
 * to GitHub is the one call nexdiary makes by itself. Every account sees the answer; switching and asking now belong
 * to the operator.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api, ApiError } from '../api/client'
import { errorText } from '../lib/errors'
import { useWhatsNew } from '../lib/whatsNew'
import { useAuth } from '../state/auth'
import { AboutPage, Notice, type BuiltWith } from '../vendor/nexui'

type About = { version: string; license: string; repo_url: string; releases_url: string; project_url: string }
type Updates = { update_check: boolean; checked: boolean; latest: string | null; newer: boolean; checked_at: string | null; release_url: string | null }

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

function sentence(error: unknown): string {
  return errorText(error instanceof ApiError ? error.code : 'internal_error')
}

export function AboutArea() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const [about, setAbout] = useState<About | null>(null)
  const [updates, setUpdates] = useState<Updates | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const { entry } = useWhatsNew(me?.version, i18n.language)

  const load = useCallback(() => {
    api<About>('/api/about').then(setAbout, (error: unknown) => setProblem(sentence(error)))
    // The answer is a side matter: when it does not come, the page simply shows none.
    api<Updates>('/api/about/updates').then(setUpdates, () => setUpdates(null))
  }, [])
  useEffect(load, [load])

  async function checkNow() {
    setBusy(true)
    try {
      setUpdates(await api<Updates>('/api/about/updates/check', { method: 'POST' }))
      setProblem(null)
    } catch (error) {
      setProblem(sentence(error))
    } finally {
      setBusy(false)
    }
  }

  async function switchCheck(on: boolean) {
    if (updates) setUpdates({ ...updates, update_check: on })
    try {
      setUpdates(await api<Updates>('/api/about/updates', { method: 'PUT', body: { update_check: on } }))
    } catch (error) {
      setProblem(sentence(error))
      load()
    }
  }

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
      updates={
        updates
          ? {
              checkDaily: updates.update_check,
              checked: updates.checked,
              latest: updates.latest,
              newer: updates.newer,
              checkedAt: updates.checked_at ? new Date(updates.checked_at).toLocaleString(i18n.language, { dateStyle: 'long', timeStyle: 'short' }) : null,
              releaseUrl: updates.release_url,
            }
          : null
      }
      operator={me?.role === 'operator'}
      onDaily={(on) => void switchCheck(on)}
      onCheck={() => void checkNow()}
      checking={busy}
      builtWith={PARTS}
      builtWithMore={
        <div data-testid="about-fonts">
          <h3 className="m-0 pt-1 text-xs font-semibold tracking-wide text-[var(--nexui-text-muted)] uppercase">{t('about.fonts')}</h3>
          <p className="m-0 text-xs leading-relaxed text-[var(--nexui-text-muted)]">{t('about.fontsText')}</p>
          <p className="m-0 text-sm">{FONTS.map((font) => `${font} (OFL-1.1)`).join(', ')}</p>
        </div>
      }
      problem={problem}
      texts={{ updatesWhatGoesOut: t('about.updates.whatGoesOut') }}
    />
  )
}
