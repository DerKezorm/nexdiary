/**
 * Server › Storage and backups, nexdiary's own card after the module's: "Verschlüsselung", what it protects against
 * and what not, said plainly, and "Hauptschlüssel sichern" (the password and the second factor once more, then the
 * file). Built from the ui kit. "Bereit fürs Internet?" is the account module's card under Sign-in now
 * (`SignInArea.tsx`), with nexdiary's points "Einträge verschlüsselt" and "Hauptschlüssel gesichert".
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api, ApiError, passkeyApi } from '../../api/client'
import { errorText } from '../../lib/errors'
import { answerWithPasskey, passkeysAvailable } from '../../lib/webauthn'
import { useAuth } from '../../state/auth'
import { Badge, Button, Buttons, Card, Dialog, Field, Notice } from '../../vendor/nexui'
import { Outcome, useAction } from './kitParts'
import { saveAsFile } from './ui'

/** "Hauptschlüssel sichern": the password and the second factor once more, then the file. */
function SaveMasterKey({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const action = useAction()
  if (!me) return null
  const withPassword = me.sign_in === 'password'
  const factor = me.totp || me.passkeys > 0
  const fetchKey = async (body: Record<string, unknown>) => {
    const file = await api<Blob>('/api/settings/master-key', { method: 'POST', body: { current_password: password, ...body }, blob: true })
    saveAsFile('nexdiary-master.key', file)
    onSaved()
  }
  return (
    <Dialog title={t('server.masterKey.save')} onClose={onClose} closeLabel={t('common.close')} testId="master-key-dialog">
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          void action.run(() => fetchKey({ code: code.trim() }))
        }}
      >
        <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{factor ? t('server.masterKey.confirmText') : t('server.masterKey.factorFirst')}</p>
        {factor && withPassword && <Field label={t('account.currentPassword')} type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" autoFocus />}
        {factor && me.totp && <Field label={t('auth.code.label')} value={code} onChange={(event) => setCode(event.target.value)} autoComplete="one-time-code" mono />}
        {action.problem && <Notice tone="danger">{errorText(action.problem, action.values)}</Notice>}
        <Buttons end>
          <Button kind="secondary" icon="X" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          {factor && me.passkeys > 0 && passkeysAvailable() && (
            <Button
              kind="secondary"
              icon="Fingerprint"
              busy={action.busy}
              disabled={withPassword && !password}
              onClick={() =>
                void action.run(async () => {
                  const { options } = await passkeyApi.confirmBegin()
                  let credential
                  try {
                    credential = await answerWithPasskey(options)
                  } catch {
                    throw new ApiError(0, 'passkey_cancelled')
                  }
                  await fetchKey({ credential })
                })
              }
            >
              {t('server.masterKey.withPasskey')}
            </Button>
          )}
          {factor && me.totp && (
            <Button kind="primary" icon="Download" type="submit" busy={action.busy} disabled={(withPassword && !password) || code.trim().length < 6}>
              {t('server.masterKey.download')}
            </Button>
          )}
        </Buttons>
      </form>
    </Dialog>
  )
}

/** "Verschlüsselung": what it protects against and what not, said plainly, and saving the master key. */
export function EncryptionCard({ savedAt, onSaved }: { savedAt: string | null; onSaved: () => void }) {
  const { t, i18n } = useTranslation()
  const [asking, setAsking] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  return (
    <Card id="encryption" icon="KeyRound" title={t('server.encryption.title')} subtitle={t('server.encryption.text')}>
      <div>
        <Badge tone="on">{t('server.encryption.on')}</Badge>
      </div>
      <p className="m-0 text-sm text-[var(--nexui-text-muted)]">
        {t('server.encryption.how1')} <code className="font-mono text-xs">/data/keys</code>
        {t('server.encryption.how2')}
      </p>
      <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t('server.encryption.honest')}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Button kind="secondary" icon="Download" onClick={() => setAsking(true)} testId="master-key-save">
          {t('server.masterKey.save')}
        </Button>
        <span className="text-xs text-[var(--nexui-text-muted)]" data-testid="master-key-saved">
          {savedAt ? t('server.masterKey.savedAt', { when: new Date(savedAt).toLocaleString(i18n.language, { dateStyle: 'long', timeStyle: 'short' }) }) : t('server.masterKey.never')}
        </span>
      </div>
      <Outcome problem={null} done={done} />
      {asking && (
        <SaveMasterKey
          onClose={() => setAsking(false)}
          onSaved={() => {
            setAsking(false)
            setDone(t('server.masterKey.saved'))
            onSaved()
          }}
        />
      )}
    </Card>
  )
}
