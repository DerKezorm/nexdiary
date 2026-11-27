/**
 * Where a text sends somebody, it names the place as the navigation of the settings names it today (plan
 * "Einstellungen", E39): "Mein Konto › Benachrichtigungen", "Server › Allgemein › Web Push", API-Schlüssel. None of the
 * places of before ("Einstellungen → Anmeldung", "Mein Konto, Sicherheit", "Mein Konto → Erinnerungen", API-Token)
 * is left, in German or in English.
 */
import german from './de.json'
import english from './en.json'
import { whatsNewTexts } from '../test/whatsNewTexts'

const newsDe = await whatsNewTexts('de')
const newsEn = await whatsNewTexts('en')

type Tree = { [key: string]: string | Tree }

function leaves(tree: Tree, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([name, value]) => {
    const key = prefix ? `${prefix}.${name}` : name
    return typeof value === 'string' ? [[key, value] as [string, string]] : leaves(value, key)
  })
}

const BEFORE: Record<'de' | 'en', RegExp[]> = {
  de: [/Einstellungen\s*(→|,|›)/, /Mein Konto\s*(→|,)/, /\bServer,\s*(Allgemein|Anmeldung|Mail|Sicherung|Speicher|Konten|Log)/, /API-Token/, /Kontoeinstellungen/, /→\s*Erinnerungen/, /Sicherungen\s*›/],
  en: [/Settings\s*(→|,|›)/, /My account\s*(→|,)/, /\bServer,\s*(General|Sign-in|Mail|Backups|Storage|Accounts|Log)/, /API tokens?\b/, /account settings/, /→\s*Reminders/, /›\s*Backups\b/],
}

// E46: a place is written group › area › card, never "…, Karte …" nor with an arrow between two places.
const FORM: RegExp[] = [/,\s*(Karte|card)\s+\S/, /(Konto|account|Server|Allgemein|General|Sicherheit|Security)\s*→/, /→\s*(Sicherheit|Security|Anmeldung|Sign-in|Verbindungen|Connections)/]

// Texts about another program, not about nexdiary's settings (Immich names its own place).
const ELSEWHERE = new Set(['settings.immich.keyHint'])

describe('the places a text names (E39)', () => {
  for (const [language, texts] of [['de', german], ['en', english]] as const) {
    it(`names no place of before in ${language}`, () => {
      const found = leaves(texts as Tree)
        .filter(([key]) => !ELSEWHERE.has(key) && !key.startsWith('whatsnew.'))
        .filter(([, text]) => [...BEFORE[language], ...FORM].some((pattern) => pattern.test(text)))
      expect(found).toEqual([])
    })
  }

  it('starts a place with its group: the limit of an account is under Server › Konten › Verwalten (E46, E48)', () => {
    expect(german.server.limitsHint).toBe('Die Grenze eines Kontos setzt du unter Server › Konten › Verwalten.')
    expect(english.server.limitsHint).toBe('You set the limit of an account under Server › Accounts › Manage.')
    // A place of the settings named by its area alone, without the group in front, is a place of before.
    const bare = /(?<!› )\b(Konten|Allgemein|Anmeldung|Sicherheit|Verbindungen|Benachrichtigungen) ›/
    for (const [key, text] of leaves(german as Tree)) expect(bare.test(text), key).toBe(false)
  })

  it('names the places of today', () => {
    expect(german.server.push.text).toContain('Mein Konto › Benachrichtigungen')
    expect(english.server.push.renewText).toContain('My account › Notifications')
    expect(german.errors.push_service_unknown).toContain('Server › Allgemein › Web Push')
    expect(german.errors.api_off).toContain('API-Schlüssel')
    expect(english.errors.token_invalid).toBe('No valid API key.')
    expect(german.ready.master_key_saved.warn).toContain('Server › Speicher und Sicherung › Hauptschlüssel sichern')
    expect(english.errors.public_url_missing).toContain('Server › Sign-in')
  })
})

// E49: "Was ist neu" points every entry, older ones too, at today's place ("wo"); its text stays as it was written.
type News = Record<string, { sections: { where: string }[] }>

describe('the places of "Was ist neu" (E49)', () => {
  const OLD: Record<'de' | 'en', RegExp> = {
    de: /Einstellungen|Mein Konto,|Mein Konto › (Aussehen|Erinnerungen)|Formular eines Anbieters|Server,/,
    en: /Settings|My account,|My account › (Look|Reminders)|the form of a provider|Server,/,
  }
  for (const [language, news] of [['de', newsDe], ['en', newsEn]] as const) {
    const wheres = Object.entries(news as News).flatMap(([version, entry]) => entry.sections.map((section) => [version, section.where] as const))
    it(`names no place of before in ${language}`, () => {
      expect(wheres.filter(([, where]) => OLD[language].test(where))).toEqual([])
    })
    it(`writes each place of the settings group › area in ${language}`, () => {
      const group = language === 'de' ? /(Mein Konto|Server)(?! ›)/ : /(My account|Server)(?! ›)/
      expect(wheres.filter(([, where]) => group.test(where))).toEqual([])
      expect(wheres.some(([, where]) => where.includes('›'))).toBe(true)
    })
  }

  it('leads to the area of today', () => {
    const where = (news: News, version: string) => news[version]!.sections.map((section) => section.where)
    expect(where(newsDe as News, '0.8.0')).toContain('Mein Konto › Verbindungen › API-Schlüssel')
    expect(where(newsDe as News, '0.2.0')).toContain('Mein Konto › Benachrichtigungen')
    expect(where(newsEn as News, '0.11.2')).toContain('Server › AI provider; Writing and Review')
  })
})
