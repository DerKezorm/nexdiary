/**
 * Every text of the post module is in the app, in German and English, through the app's own i18n, and the mail
 * server card shows the module's fields in the module's order. Copied once by the module's `tools/sync.py` to
 * `frontend/src/nexpost.test.ts`; then the app's file. Fill in the places marked APP.
 */
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it } from 'vitest'

import { MailCard, type ServerSettings } from './pages/settings/ServerCards'

import { MAIL_FIELDS, mailErrorKey, postVariables, warnUnencrypted } from './vendor/nexpost/post'
import de from './vendor/nexpost/post.de.json'
import en from './vendor/nexpost/post.en.json'
// APP: the app's i18n instance after its set-up (with the module's files merged into the resources and
// interpolation.defaultVariables: postVariables(APP_NAME)).
import i18n from './i18n'

// APP: the app's name as its container is called.
const APP_NAME = 'nexdiary'
// APP: the fields the app's mail server card shows, top to bottom (MAIL_FIELDS): nexdiary's card lays them out by
// MAIL_FIELDS itself (pages/settings/ServerCards.tsx, MailCard), held to it by the test at the end.
const APP_FIELDS: readonly string[] = MAIL_FIELDS

type Tree = { [key: string]: string | Tree }

function leaves(tree: Tree, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([name, value]) => {
    const key = prefix ? `${prefix}.${name}` : name
    return typeof value === 'string' ? [[key, value] as [string, string]] : leaves(value, key)
  })
}

// `count` for "Wartende Mails: {{count}}" (post 1.1.0); the module's template does not name it yet.
const values = { email: 'kim@example.com', when: 'today', error: 'mail_unreachable', count: '3' }
const fill: Record<string, string> = { ...postVariables(APP_NAME), ...values }

describe('the post texts', () => {
  for (const [language, tree] of [['de', de], ['en', en]] as const) {
    it(`are all in the app in ${language}, word for word`, async () => {
      await i18n.changeLanguage(language)
      for (const [key, text] of leaves(tree as Tree)) {
        const expected = text.replace(/\{\{(\w+)\}\}/g, (_, name: string) => fill[name] ?? '')
        expect(i18n.t(key, values), key).toBe(expected)
      }
    })
  }
})

describe('the mail server card', () => {
  it('shows the fields of the module in its order', () => {
    expect(APP_FIELDS).toEqual(MAIL_FIELDS)
  })

  it('warns without encryption and names every error', () => {
    expect(warnUnencrypted({ security: 'none', user: 'robot', password: '', passwordSet: false })).toBe(true)
    expect(mailErrorKey('mail_off')).toBe('mail.error.mail_off')
    expect(mailErrorKey('something')).toBe('mail.error.unknown')
  })
})

describe("nexdiary's mail server card", () => {
  const settings = {
    public_url: 'https://diary.example.com', password_login: true, two_factor_required: false, master_key_saved_at: null, backup_schedule: 'off', backup_keep: 7,
    smtp_host: 'mail.example.com', smtp_port: 587, smtp_security: 'starttls', smtp_user: 'robot', smtp_password_set: true, smtp_from: 'diary@example.com',
    smtp_sender_name: '', mail_last_ok_at: '2026-11-25T08:00:00Z', mail_last_error: 'mail_auth_refused', mail_last_error_at: '2026-11-24T08:00:00Z',
    api_tokens_allowed: true, update_check: true, storage_per_person_gb: 0,
  } as ServerSettings

  it('shows the fields in the order of MAIL_FIELDS, the port follows the encryption, a warning without it, the last result', async () => {
    await i18n.changeLanguage('de')
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    const server = { settings, save: async () => undefined, busy: false, problem: null, done: null, values: {} } as unknown as Parameters<typeof MailCard>[0]['server']
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => root.render(createElement(MailCard, { server })))
    try {
      const form = host.querySelector('[data-testid="mail-form"]')!
      const labels = [...form.querySelectorAll('label > span:first-child')].map((label) => label.textContent)
      const words: Record<(typeof MAIL_FIELDS)[number], string> = { server: 'mail.server', port: 'mail.port', security: 'mail.security', user: 'mail.user', password: 'mail.password', sender: 'mail.sender', senderName: 'mail.senderName' }
      expect(labels).toEqual(APP_FIELDS.map((field) => i18n.t(words[field as (typeof MAIL_FIELDS)[number]])))
      expect(form.querySelector('[data-testid="mail-unencrypted"]')).toBeNull()
      const select = form.querySelector('select')!
      const choose = async (value: string) =>
        act(async () => {
          select.value = value
          select.dispatchEvent(new Event('change', { bubbles: true }))
        })
      await choose('tls')
      expect((form.querySelector('input[type="number"]') as HTMLInputElement).value).toBe('465')
      await choose('none')
      expect((form.querySelector('input[type="number"]') as HTMLInputElement).value).toBe('25')
      expect(form.querySelector('[data-testid="mail-unencrypted"]')?.textContent).toBe(i18n.t('mail.warningUnencrypted'))
      expect(host.querySelector('[data-testid="mail-last"]')?.textContent).toContain(i18n.t('mail.error.mail_auth_refused'))
    } finally {
      act(() => root.unmount())
      host.remove()
    }
  })
})
