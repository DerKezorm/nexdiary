import { ApiError } from '../api/client'
import i18n from '../i18n'
import { accountErrorKeyOf } from '../vendor/nexkonten/konten'
import { mailErrorKey } from '../vendor/nexpost/post'
import { oidcErrorKey, oidcFormErrorKey } from '../vendor/nexoidc/oidc'

/** The codes nexdiary answered with before the shared account module, and the module's names for them (the server's
 * `konten_store.OLD_CODES` the other way round): the server keeps answering with these. */
export const OLD_ACCOUNT_CODES: Readonly<Record<string, string>> = {
  invalid_account_name: 'username_invalid',
  name_taken: 'username_taken',
  invalid_email: 'email_invalid',
  sign_in_again: 'fresh_sign_in_needed',
  totp_code_wrong: 'code_wrong',
  totp_enrolment_expired: 'enrolment_expired',
  second_factor_required: 'factor_required',
}

/** Codes the module knows that say something wider or more exact in nexdiary: a day, a photo or a note that is gone;
 * a picture with the formats and the size nexdiary takes. nexdiary's own sentence first. */
const OWN_FIRST = new Set(['not_found', 'avatar_too_large', 'avatar_not_a_picture'])

/**
 * The sentence for a server's error code, in the language of the page; an unknown code gets the general one. The codes
 * of the shared account and post modules bring their sentences with the modules (`account.*`, `mail.error.*`), the
 * same in every nex app; a code of the shared sign-in module (`vendor/nexoidc`) that nexdiary has no sentence of its
 * own for takes that module's.
 */
export function errorText(code: string, values: Record<string, unknown> = {}): string {
  const own = `errors.${code}`
  if (OWN_FIRST.has(code) && i18n.exists(own)) return i18n.t(own, values)
  // The module's own code rides along where one old code stands for several (``account_code``, ``accountErrorKeyOf``).
  const account = accountErrorKeyOf({ code, account_code: typeof values.account_code === 'string' ? values.account_code : null }, OLD_ACCOUNT_CODES)
  if (account !== 'account.error.unknown' && i18n.exists(account)) return i18n.t(account, values)
  const mail = mailErrorKey(code)
  if (mail !== 'mail.error.unknown' && i18n.exists(mail)) return i18n.t(mail, values)
  if (i18n.exists(own)) return i18n.t(own, values)
  // The fixed codes of sign-in through a provider bring their sentences with the shared module (`oidc.error.*`).
  const signIn = oidcErrorKey(code) ?? oidcFormErrorKey(code)
  return signIn ? i18n.t(signIn, values) : i18n.t('errors.internal_error')
}

/** What a way back from a provider says in the address (`?error=`): a fixed sign-in code in the shared module's words
 * (the same in every nex app), one of nexdiary's own as such; never the raw code. */
export function signInErrorText(code: string): string {
  const signIn = oidcErrorKey(code)
  return signIn ? i18n.t(signIn) : errorText(code)
}

/** The sentence for whatever went wrong, with the values the server sent along ("at least {{minimum}} characters"). */
export function problemText(error: unknown): string {
  return error instanceof ApiError ? errorText(error.code, error.values) : errorText('internal_error')
}
