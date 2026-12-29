/**
 * The way to a fresh sign-in, for an account without a password whose change was refused with `sign_in_again` (the
 * server names its providers along): a button per provider, there and back to this page (`startAddress`). `fresh` asks
 * the provider for the sign-in again, it does not pass its running session through. The notice stands above the form,
 * out of sight on a phone where the button "Save" was pressed: it comes into view.
 */
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

import { go, startAddress } from '../../lib/providers'
import { Button, Buttons } from '../../vendor/nexui'

export function SignInAgain({ providers }: { providers: unknown }) {
  const { t } = useTranslation()
  const list = Array.isArray(providers) ? (providers as { slug: string; label: string }[]) : []
  const place = useRef<HTMLDivElement>(null)
  const some = list.length > 0
  useEffect(() => {
    // Not every environment has it (jsdom).
    if (some) place.current?.scrollIntoView?.({ block: 'center' })
  }, [some])
  if (list.length === 0) return null
  const here = window.location.pathname + window.location.search
  return (
    <div ref={place} className="mt-2" data-testid="sign-in-again">
      <Buttons>
        {list.map((provider) => (
          <Button key={provider.slug} kind="secondary" icon="LogIn" size="sm" onClick={() => go(startAddress(provider.slug, { next: here, fresh: true }))}>
            {t('oidc.login.button', { name: provider.label })}
          </Button>
        ))}
      </Buttons>
    </div>
  )
}
