/**
 * Signing in and confirming with a passkey through the module's `getPasskey`: the server's options as JSON text, and
 * a closed dialog of the browser said as `cancelled`, the word `passkeyProblem` knows.
 */
import { answerWithPasskey } from './webauthn'

const OPTIONS = JSON.stringify({ challenge: 'aGVsbG8', rpId: 'diary.example.com', allowCredentials: [{ id: 'AQID', type: 'public-key' }] })

function bytes(text: string): ArrayBuffer {
  return new TextEncoder().encode(text).buffer as ArrayBuffer
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('answering with a passkey', () => {
  it('reads the options as JSON text, hands the browser buffers and gives its answer back as JSON', async () => {
    const get = vi.fn(async () => ({
      id: 'key', rawId: bytes('key'), type: 'public-key', authenticatorAttachment: 'platform',
      response: { clientDataJSON: bytes('hi'), authenticatorData: bytes('data'), signature: bytes('sig'), userHandle: bytes('me') },
      getClientExtensionResults: () => ({}),
    }))
    vi.stubGlobal('navigator', { credentials: { get } })
    const answer = await answerWithPasskey(OPTIONS)
    const asked = (get.mock.calls[0] as unknown as [{ publicKey: PublicKeyCredentialRequestOptions }])[0].publicKey
    expect(new TextDecoder().decode(asked.challenge as ArrayBuffer)).toBe('hello')
    expect(new Uint8Array(asked.allowCredentials?.[0].id as ArrayBuffer)).toEqual(new Uint8Array([1, 2, 3]))
    expect(answer).toMatchObject({ id: 'key', rawId: 'a2V5', type: 'public-key', response: { clientDataJSON: 'aGk', signature: 'c2ln', userHandle: 'bWU' } })
  })

  it('says "cancelled" when the person closes the dialog, and passes every other error on', async () => {
    vi.stubGlobal('navigator', { credentials: { get: vi.fn(async () => Promise.reject(new DOMException('closed', 'NotAllowedError'))) } })
    await expect(answerWithPasskey(OPTIONS)).rejects.toThrow('cancelled')
    vi.stubGlobal('navigator', { credentials: { get: vi.fn(async () => null) } })
    await expect(answerWithPasskey(OPTIONS)).rejects.toThrow('cancelled')
    const other = new DOMException('no', 'SecurityError')
    vi.stubGlobal('navigator', { credentials: { get: vi.fn(async () => Promise.reject(other)) } })
    await expect(answerWithPasskey(OPTIONS)).rejects.toBe(other)
  })
})
