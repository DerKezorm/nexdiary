/**
 * Signing in with a passkey, and confirming with one. The browser's side (WebAuthn: options between JSON and the
 * browser's buffers, the answer back as JSON) is the shared account module's (konten 1.4.0,
 * `vendor/nexkonten/webauthn`); adding a passkey lives in its `PasskeysBox`. The server sends the options as JSON text,
 * which the module reads as well.
 */
import { getPasskey, passkeysSupported, PasskeyStop } from '../vendor/nexkonten/webauthn'

/** Passkeys only exist on HTTPS or localhost, and only in browsers that have the API. */
export const passkeysAvailable = passkeysSupported

/** Asks the browser to sign the challenge with one of the account's keys. Closing the browser's dialog throws
 * `Error('cancelled')`, as before (`passkeyProblem` says `passkey_cancelled`). */
export async function answerWithPasskey(options: unknown): Promise<Record<string, unknown>> {
  try {
    return await getPasskey(options)
  } catch (error) {
    if (error instanceof PasskeyStop) throw new Error('cancelled', { cause: error })
    throw error
  }
}
