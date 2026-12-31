/**
 * The way to a fresh sign-in, for an account without a password whose change was refused with `sign_in_again` (the
 * server names its providers along): a button per provider, there and back to this page (`signInAgain`). `fresh` asks
 * the provider for the sign-in again, it does not pass its running session through. The notice stands above the form,
 * out of sight on a phone where the button "Save" was pressed: it comes into view.
 */
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

import { go, signInAgain } from '../../lib/providers'
import { Button, Buttons } from '../../vendor/nexui'

export function SignInAgain({ refusal }: { refusal: unknown }) {
  const { t } = useTranslation()
  const list = signInAgain(refusal, t, go)
  const place = useRef<HTMLDivElement>(null)
  const some = list.length > 0
  useEffect(() => {
    // Not every environment has it (jsdom).
    if (some) place.current?.scrollIntoView?.({ block: 'center' })
  }, [some])
  if (list.length === 0) return null
  return (
    <div ref={place} className="mt-2" data-testid="sign-in-again">
      <Buttons>
        {list.map((way) => (
          <Button key={way.key} kind="secondary" icon="LogIn" size="sm" onClick={way.go}>
            {way.label}
          </Button>
        ))}
      </Buttons>
    </div>
  )
}
