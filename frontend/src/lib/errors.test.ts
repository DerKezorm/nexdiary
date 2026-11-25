/** A refusal that names a limit says it in the sentence: "at most 20 MB", never a raw placeholder. */
import '../i18n'
import { changeLanguage } from '../i18n'
import { errorText } from './errors'

describe('the sentence for an error', () => {
  it('fills in what the server sent along', async () => {
    await changeLanguage('de', false)
    expect(errorText('avatar_too_large', { max_mb: 20 })).toBe('Das Bild ist zu groß, höchstens 20 MB.')
    await changeLanguage('en', false)
    expect(errorText('too_large', { max_mb: 16 })).toBe('The file is larger than allowed, at most 16 MB.')
  })

  it('falls back to the general sentence for a code it does not know', async () => {
    await changeLanguage('en', false)
    expect(errorText('no_such_code')).toBe(errorText('internal_error'))
  })

  it("says the codes nexdiary answered with before in the account module's words", async () => {
    await changeLanguage('de', false)
    expect(errorText('name_taken')).toBe('Diesen Benutzernamen hat schon jemand.')
    expect(errorText('invalid_account_name')).toBe('2 bis 64 Zeichen: a bis z, Ziffern, Punkt, Bindestrich, Unterstrich.')
    expect(errorText('totp_code_wrong')).toBe('Der Code stimmt nicht.')
    expect(errorText('wrong_credentials')).toBe('Benutzername, E-Mail oder Passwort stimmt nicht.')
    expect(errorText('password_too_short', { minimum: 12 })).toBe('Das Passwort braucht mindestens 12 Zeichen.')
    // A code of a mail that did not go out comes with the post module.
    expect(errorText('mail_auth_refused')).toBe('Der Mailserver hat Benutzer oder Passwort abgelehnt.')
    // nexdiary's own sentence where it says more than the module's.
    expect(errorText('not_found')).toBe('Nicht gefunden, oder für dich nicht offen.')
  })
})
