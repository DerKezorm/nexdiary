/**
 * Languages, as in nexlore. English, German and French ship with the app; the operator can add more as JSON files, which the
 * server offers under `/api/locales` (the shared module sprachen: `vendor/nexsprachen`, its list, texts and menus).
 *
 * English is always loaded and is the fallback: an added language may be incomplete, and whatever it leaves out
 * appears in English instead of as a raw key. An added file for `en` or `de` is laid over the shipped texts, so a
 * wording can be changed without a release.
 *
 * Texts are rendered as text by React. No translation is ever put into the page as HTML, because an added file
 * comes from outside the code.
 *
 * The texts of sign-in through providers (`oidc.…`) come with the shared module `vendor/nexoidc`, the same words in
 * every nex app; they are merged in here, `{{app}}` says "nexdiary" and `{{slug}}` "nexdiary". So are those of accounts
 * (`account.…`, the shared module `vendor/nexkonten`) and of system mail (`mail.…`, `vendor/nexpost`), in German,
 * English and French.
 */

import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import { kontenVariables } from '../vendor/nexkonten/konten'
import kontenDe from '../vendor/nexkonten/konten.de.json'
import kontenEn from '../vendor/nexkonten/konten.en.json'
import kontenFr from '../vendor/nexkonten/konten.fr.json'
import { postVariables } from '../vendor/nexpost/post'
import postDe from '../vendor/nexpost/post.de.json'
import postEn from '../vendor/nexpost/post.en.json'
import postFr from '../vendor/nexpost/post.fr.json'
import { oidcVariables, oidcWording } from '../vendor/nexoidc/oidc'
import oidcDe from '../vendor/nexoidc/oidc.de.json'
import oidcEn from '../vendor/nexoidc/oidc.en.json'
import { ownLanguages, type BuiltIn, type LanguageOption } from '../vendor/nexsprachen/languages'
import { languageForModules, type Texts as FileTexts } from '../vendor/nexsprachen/sprachen'
import ownDe from './de.json'
import ownEn from './en.json'
import ownFr from './fr.json'
import oidcFr from './oidc.fr.json'

type Texts = Record<string, unknown>

/** nexdiary's own texts with the shared texts of sign-in (nexdiary has invitations and more than one account),
 * accounts and system mail. */
const en: Texts = { ...ownEn, ...oidcWording(oidcEn, { singleAccount: false, invitations: true }), ...kontenEn, ...postEn }
const de: Texts = { ...ownDe, ...oidcWording(oidcDe, { singleAccount: false, invitations: true }), ...kontenDe, ...postDe }
/**
 * The shared module has no French yet, so nexdiary keeps the French words of the module next to its own, in the same
 * shape as `oidc.en.json` (the file nexpaper ships). When the module brings `oidc.fr.json` itself, this file goes to the
 * module.
 */
const fr: Texts = { ...ownFr, ...oidcWording(oidcFr, { singleAccount: false, invitations: true }), ...kontenFr, ...postFr }
/** What `{{app}}` stands for in the shared texts. */
export const APP_NAME = 'nexdiary'

export const SHIPPED: Record<string, { name: string; texts: Texts }> = {
  en: { name: 'English', texts: en },
  de: { name: 'Deutsch', texts: de },
  fr: { name: 'Français', texts: fr },
}

export type { LanguageOption }

/** The languages nexdiary ships, each named in itself, as the server's `AppConfig.built_in`. */
export const BUILT_IN: BuiltIn = [
  { code: 'de', name: 'Deutsch' },
  { code: 'en', name: 'English' },
  { code: 'fr', name: 'Français' },
]

/** The operator's own languages (the shared module sprachen), asked for once per page load. */
export const own = ownLanguages({ base: '/api/locales' })

const FALLBACK = 'en'
const STORAGE_KEY = 'nexdiary.language'
const CODE = /^[a-z]{2,3}(?:-(?:[A-Z]{2}|[A-Z][a-z]{3}))?$/

/** Shipped texts first, the operator's file on top. False when there is nothing for this code at all. */
async function loadTexts(code: string): Promise<boolean> {
  const texts = await own.texts(code)
  if (texts) i18n.addResourceBundle(code, 'translation', texts, true, true)
  return code in SHIPPED || texts !== null
}

/** The choices of the language menu: Deutsch, English and every added one in its place among them, by name. */
export function languageOptions(): Promise<LanguageOption[]> {
  return own.options(BUILT_IN)
}

function storedLanguage(): string | null {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    return stored && CODE.test(stored) ? stored : null
  } catch {
    return null
  }
}

/** The first browser language nexdiary ships (only the language part counts: `de-AT` is `de`). */
export function browserLanguage(): string {
  for (const wanted of navigator.languages ?? [navigator.language]) {
    const primary = wanted.toLowerCase().split(/[-_]/)[0]
    if (primary in SHIPPED) return primary
  }
  return FALLBACK
}

// The shipped languages at once, so the first picture is never raw keys; an added one follows from the server.
const first = storedLanguage() ?? browserLanguage()
i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, de: { translation: de }, fr: { translation: fr } },
  lng: first in SHIPPED ? first : FALLBACK,
  fallbackLng: FALLBACK,
  interpolation: { escapeValue: false, defaultVariables: { ...oidcVariables(APP_NAME), ...postVariables(APP_NAME), ...kontenVariables(APP_NAME) } },
  returnNull: false,
})
document.documentElement.lang = i18n.language
if (!(first in SHIPPED)) void changeLanguage(first, false)
else void loadTexts(first).then(() => speak(first))

/** The page speaks `code`: first the modules get the operator's words of it (the group `_module` of an added file, over
 * their own tables; sprachen 1.1.0, ui 1.4.0), then i18next, so whatever draws anew reads the new words. */
async function speak(code: string): Promise<void> {
  languageForModules(code, i18n.getResourceBundle(code, 'translation'))
  document.documentElement.lang = code
  await i18n.changeLanguage(code)
}

/** Switches the page to a language; false when nexdiary has none by that code. */
export async function changeLanguage(code: string, remember = true): Promise<boolean> {
  if (!(await loadTexts(code))) return false
  if (remember) {
    try {
      localStorage.setItem(STORAGE_KEY, code)
    } catch {
      // Then the choice only holds until the next reload.
    }
  }
  await speak(code)
  return true
}

/** "As the browser" (konten 1.2.0): the page forgets a language chosen in it before and speaks the browser's again. */
export async function followBrowser(): Promise<boolean> {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Nothing was kept.
  }
  return changeLanguage(browserLanguage(), false)
}

/** The English texts, the base of the template of the card "Sprachen" (`i18n/template.ts` adds the modules' words under
 * `_module`, the module adds `_meta`). */
export const ENGLISH = en as FileTexts

export default i18n
