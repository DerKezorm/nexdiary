/**
 * My account › Security, as the shared account module lays it out (`PAGES.security`): its parts top to bottom, one
 * under the other: the password (with when it was changed last), then the module's boxes (konten 1.5.0,
 * `SecurityBoxes`, E70): the second factor ("On"/"Off") with its recovery codes, the passkeys, "Signed-in devices"
 * with "Sign out everywhere else"; then "Mail at a new sign-in" and nexdiary's own part, the box of the shared sign-in
 * module with the providers to link (`MyProviders`, oidc 1.4.0; `pageOrder`). Above the page the module's notices: the second factor switched off on the server, a password set
 * through the operator's link, and what still has access after a new password. nexdiary hands the boxes its calls
 * (`securityCalls`), its account, its error words and loading the account again after a change.
 */
import { ShieldCheck } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'

import { authApi, securityCalls, type Me, type MyProvider } from '../../api/client'
import { AccountButton } from '../../components/AccountButton'
import { PasswordConfirmField } from '../../components/PasswordConfirm'
import { confirmOf } from '../../lib/accountButton'
import { errorText, problemText } from '../../lib/errors'
import { usePasswordConfirm } from '../../lib/passwordConfirm'
import { go, signInAgain } from '../../lib/providers'
import { useAuth } from '../../state/auth'
import { accessKindText, fieldLabel, PAGES, PASSWORD_MIN, passwordChanged } from '../../vendor/nexkonten/konten'
import {
  PasskeysBox,
  RemainingAccess as ModuleRemainingAccess,
  SecondFactorBoxes,
  SecondFactorOffNotice as ModuleSecondFactorOffNotice,
  SessionsBox,
  type SecurityAccount,
} from '../../vendor/nexkonten/SecurityBoxes'
import { MyProviders, type MyProviderCalls } from '../../vendor/nexoidc/MyProviders'
import { Box, Card, CheckboxRow, ConfirmDialog, Field, formatDay, Notice } from '../../vendor/nexui'
import { pagePart } from './accountPages'

/** The calls of the box "Sign-in providers"; a constant, so that the box reads its list once. */
const PROVIDER_CALLS: MyProviderCalls<MyProvider> = { mine: authApi.myProviders, link: authApi.linkStart, unlink: authApi.unlink }

/** What the module's boxes need to know of the own account. */
// eslint-disable-next-line react-refresh/only-export-components
export function securityAccount(me: Me): SecurityAccount {
  return {
    app: 'nexdiary',
    name: me.name,
    // An account without a password sets up no app (its provider checks the second factor, `oidc_account`); one it
    // has from before it turns off after a fresh sign-in there. Every second factor has its codes, a passkey too.
    withPassword: me.sign_in === 'password',
    totp: me.totp,
    factorState: me.factor_state,
    recoveryLeft: me.two_factor_recovery_left,
    factorRequired: me.second_factor_required,
    passkeys: me.passkeys,
    passkeysAllowed: me.passkeys_allowed,
    passkeysCanAdd: me.passkeys_can_add,
    operator: me.role === 'operator',
  }
}

/** The emergency hammer is down (`NEXDIARY_SECOND_FACTOR_OFF`, the module's `NOTICES`): said plainly at the top of the
 * own account and of the operator's sign-in settings, as long as the server says so. */
export function SecondFactorOffNotice({ on }: { on?: boolean }) {
  const { t } = useTranslation()
  return <ModuleSecondFactorOffNotice t={t} on={on} />
}

/** The notices at the top of the account pages, while the server says so: the hammer, the operator's link, and what
 * still has access after a password set through a link. */
export function AccountNotices({ me }: { me: Me }) {
  const { t } = useTranslation()
  const { setMe, refresh } = useAuth()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <>
      <SecondFactorOffNotice on={me.second_factor_off} />
      {me.password_reset_notice && (
        <Notice tone="warn" title={t('account.resetByOperator')} testId="reset-by-operator">
          {problem && <p className="m-0 text-[var(--nexui-danger)]">{problem}</p>}
          <div className="mt-2">
            <AccountButton name="done" onClick={() => authApi.resetNoticeSeen().then(setMe, (error) => setProblem(problemText(error)))}>
              {t('common.done')}
            </AccountButton>
          </div>
        </Notice>
      )}
      {me.new_password_origin && <RemainingAccess onDone={() => void refresh()} />}
    </>
  )
}

/** After a password set through a link: what still has access (API tokens, passkeys; each with its kind),
 * "Disconnect all", or put the list away; the module's box. Disconnecting needs a sign-in of the last minutes; the
 * server says so otherwise. With nothing left that has access the box stays away (no `byOperator`): the operator's
 * link has its own notice above (`password_reset_notice`, read on its own), a link the person asked for needs none. */
export function RemainingAccess({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation()
  const calls = useMemo(
    () => ({
      ...securityCalls,
      access: () =>
        securityCalls
          .access()
          .then((found) => found.map((entry) => (accessKindText(entry.kind) ? { ...entry, label: `${t(accessKindText(entry.kind))}: ${entry.label}` } : entry))),
    }),
    [t],
  )
  return <ModuleRemainingAccess t={t} problem={problemText} calls={calls} onDone={onDone} />
}

/** The whole page "Security"; while the second factor still has to be set up, only its parts (the server answers
 * nothing else then). */
export function SecurityCard({ me }: { me: Me }) {
  const { t, i18n } = useTranslation()
  const { setMe, refresh } = useAuth()
  const [params] = useSearchParams()
  const restricted = Boolean(me.second_factor_setup_required)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  // A second factor or a passkey that was the first: its recovery codes, shown once in the part "Recovery codes"
  // (for every account, one without a password too: every second factor has its codes).
  const [codes, setCodes] = useState<string[] | null>(null)

  const run = useCallback(
    async (work: () => Promise<unknown>, success = '') => {
      setBusy(true)
      setProblem(null)
      setDone(null)
      try {
        await work()
        setDone(success || null)
        return true
      } catch (error) {
        setProblem(problemText(error))
        return false
      } finally {
        setBusy(false)
      }
    },
    [],
  )

  const account = securityAccount(me)
  const common = { t, problem: problemText, language: i18n.language, calls: securityCalls }
  /** An account without a password whose change needs a fresh sign-in finds the way to its provider in the dialog. */
  const again = (error: unknown) => signInAgain(error, t, go)
  const mail = pagePart('security', 'newSignInMail')
  return (
    <Card id="security" icon={ShieldCheck} title={t(PAGES.security.title)} testId="security-card">
      {restricted && <Notice tone="warn">{t('me.setupFirst')}</Notice>}
      <div aria-live="polite" className="flex flex-col gap-2 empty:hidden">
        {problem && <Notice tone="danger">{problem}</Notice>}
        {done && <Notice tone="ok">{done}</Notice>}
      </div>
      {!restricted && <PasswordBox me={me} onDone={(text) => setDone(text)} />}
      <SecondFactorBoxes {...common} account={account} onChanged={refresh} codes={codes} onCodes={setCodes} signInAgain={again} />
      {/* The codes of a first passkey go to the part "Recovery codes" above. */}
      <PasskeysBox {...common} account={account} onChanged={refresh} onCodes={setCodes} signInHref="/settings/sign-in" signInAgain={again} />
      {!restricted && (
        <>
          <SessionsBox {...common} busy={busy} onEverywhere={() => run(() => authApi.logoutOthers(), t('me.devices.endedAll'))} />
          <CheckboxRow
            label={t(mail.title)}
            hint={t(mail.hint)}
            checked={me.profile.notify_login !== false}
            disabled={busy}
            testId="new-sign-in-mail"
            onChange={(on) => void run(async () => setMe(await authApi.newSignInMail(on)))}
          />
          {/* nexdiary's own part comes after the module's (`pageOrder`): the sign-in providers to link. */}
          <MyProviders<MyProvider> t={t} calls={PROVIDER_CALLS} problem={problemText} linked={params.get('linked')} error={params.get('error')} onChanged={refresh} go={go} />
        </>
      )}
    </Card>
  )
}

/** "Password": when it was changed last, and "Change password" in a dialog (the current one, the new one twice). */
function PasswordBox({ me, onDone }: { me: Me; onDone: (text: string) => void }) {
  const { t, i18n } = useTranslation()
  const [changing, setChanging] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const again = usePasswordConfirm(next)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (me.sign_in !== 'password') return null
  const min = me.min_password ?? PASSWORD_MIN
  const close = () => {
    setChanging(false)
    setCurrent('')
    setNext('')
    again.clear()
    setProblem(null)
  }
  const part = pagePart('security', 'password')
  // "Last changed on …" or "not known" (a password of 0.12.0), the module's words (``passwordChanged``).
  const changed = passwordChanged(me.password_changed_at)
  const changedText = t(changed.text, { day: changed.date ? formatDay(changed.date, i18n.language) : '' })
  return (
    <>
      <Box
        title={t(part.title)}
        hint={changedText}
        testId="password-row"
        actions={<AccountButton name="account.passwordChange" testId="password-change" onClick={() => setChanging(true)} />}
      />
      {changing && (
        <ConfirmDialog
          title={t('account.passwordChange')}
          confirm={confirmOf('resetSubmit', t('me.password.submit'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={busy}
          error={problem}
          onCancel={close}
          onConfirm={() => {
            if (!current) return setProblem(errorText('current_password_missing'))
            if (next.length < min) return setProblem(errorText('password_too_short', { minimum: min }))
            setProblem(null)
            if (!again.matches()) return
            setBusy(true)
            authApi
              .password(current, next, again.confirm)
              .then(
                () => {
                  close()
                  onDone(t('me.password.done'))
                },
                (error) => setProblem(problemText(error)),
              )
              .finally(() => setBusy(false))
          }}
        >
          <Field label={t('account.currentPassword')} value={current} onChange={(event) => setCurrent(event.target.value)} type="password" autoComplete="current-password" />
          <Field label={t(fieldLabel('change', 'newPassword'))} value={next} onChange={(event) => setNext(event.target.value)} type="password" autoComplete="new-password" hints={[t('account.passwordRules', { minimum: min })]} />
          <PasswordConfirmField value={again.confirm} onChange={again.setConfirm} mismatch={again.mismatch} />
        </ConfirmDialog>
      )}
    </>
  )
}
