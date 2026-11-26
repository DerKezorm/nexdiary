/**
 * My account › Security, as the shared account module lays it out (`PAGES.security`, konten 0.3.6, the same as in
 * nexnotes and nextasks): its parts top to bottom, one under the other, each a `Box` of the shared kit with the
 * module's heading, hint and buttons: the password (with when it was changed last), the second factor ("On"/"Off"),
 * the recovery codes, the passkeys, "Signed-in devices" with "Sign out everywhere else", and "Mail at a new sign-in";
 * then nexdiary's own part, the sign-in providers to link (`pageOrder`). Above the page the module's notices: the
 * second factor switched off on the server, a password set through the operator's link, and what still has access
 * after a new password. Every button of the module through `AccountButton` (kind and symbol from `BUTTONS`).
 */
import { Fingerprint, KeyRound, Laptop, ShieldCheck, Smartphone } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'

import { authApi, passkeyApi, type AccessEntry, type Enrolment, type Me, type MyProvider, type Passkey, type SignedSession } from '../../api/client'
import { AccountButton } from '../../components/AccountButton'
import { PasswordConfirmField } from '../../components/PasswordConfirm'
import { KeepCodes, RecoveryCodes } from '../../components/RecoveryCodes'
import { ago, daysAgo } from '../../lib/ago'
import { confirmOf } from '../../lib/accountButton'
import { errorText, problemText, signInErrorText } from '../../lib/errors'
import { usePasswordConfirm } from '../../lib/passwordConfirm'
import { go } from '../../lib/providers'
import { createPasskey, passkeysAvailable } from '../../lib/webauthn'
import { useAuth } from '../../state/auth'
import { PasskeyAddition } from '../../vendor/nexkonten/AccountCards'
import { accessKindText, confirmLine, fieldLabel, PAGES, PASSWORD_MIN, passwordChanged, SECOND_FACTOR_STATE } from '../../vendor/nexkonten/konten'
import { Badge, Box, Card, CheckboxRow, ConfirmDialog, Field, Notice, Row, Rows } from '../../vendor/nexui'
import { pagePart } from './accountPages'

/** Below this many recovery codes the account is told to make new ones. */
const LOW_CODES = 3

/** The emergency hammer is down (`NEXDIARY_SECOND_FACTOR_OFF`, the module's `NOTICES`): said plainly at the top of the
 * own account and of the operator's sign-in settings, as long as the server says so. */
export function SecondFactorOffNotice({ on }: { on?: boolean }) {
  const { t } = useTranslation()
  if (!on) return null
  return (
    <Notice tone="warn" title={t('account.secondFactorOff')} testId="second-factor-off">
      {t('account.secondFactorOffHint')}
    </Notice>
  )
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

/** After a password set through a link: what still has access (API tokens, passkeys), "Disconnect all", or put the
 * list away. Disconnecting needs a sign-in of the last minutes; the server says so otherwise. */
export function RemainingAccess({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation()
  const [entries, setEntries] = useState<AccessEntry[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  useEffect(() => {
    authApi.access().then((answer) => setEntries(answer.access), () => setEntries([]))
  }, [])
  if (entries === null || entries.length === 0) return null
  const finish = (call: () => Promise<unknown>) => {
    setProblem(null)
    call().then(onDone, (error) => setProblem(problemText(error)))
  }
  return (
    <Notice tone="warn" title={t('account.remainingAccess')} testId="remaining-access">
      <ul className="m-0 list-disc pl-5">
        {entries.map((entry) => (
          <li key={`${entry.kind}-${entry.id}`}>
            {accessKindText(entry.kind) ? `${t(accessKindText(entry.kind))}: ${entry.label}` : entry.label}
          </li>
        ))}
      </ul>
      {problem && <p className="m-0 mt-2 text-[var(--nexui-danger)]">{problem}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <AccountButton name="account.disconnectAll" onClick={() => finish(() => authApi.disconnectAll())} />
        <AccountButton name="done" onClick={() => finish(() => authApi.accessSeen())}>
          {t('common.done')}
        </AccountButton>
      </div>
    </Notice>
  )
}

/** The codes, shown once right after they were made, to copy or keep as a file, and "I have them". */
function FreshCodes({ codes, me, onDone }: { codes: string[]; me: Me; onDone: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-col gap-3" data-testid="fresh-codes">
      <Notice tone="warn" title={t('auth.codes.title')}>
        {t('twofactor.codesLead')}
      </Notice>
      <RecoveryCodes codes={codes} />
      <div className="flex flex-wrap gap-2">
        <KeepCodes codes={codes} account={me.name} />
        <AccountButton name="done" onClick={onDone}>
          {t('twofactor.codesDone')}
        </AccountButton>
      </div>
    </div>
  )
}

/** The own password, or the line saying a fresh sign-in at the provider confirms instead (an account without one). */
function OwnPassword({ withPassword, value, onChange }: { withPassword: boolean; value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation()
  if (!withPassword) return <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t(confirmLine(false))}</p>
  return <Field label={t('account.currentPassword')} value={value} onChange={(event) => onChange(event.target.value)} type="password" autoComplete="current-password" />
}

/** The whole page "Security"; while the second factor still has to be set up, only its parts (the server answers
 * nothing else then). */
export function SecurityCard({ me }: { me: Me }) {
  const { t } = useTranslation()
  const { setMe, refresh } = useAuth()
  const restricted = Boolean(me.second_factor_setup_required)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  // A second factor or a passkey that was the first: its recovery codes, shown once.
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

  const mail = pagePart('security', 'newSignInMail')
  return (
    <Card id="security" icon={ShieldCheck} title={t(PAGES.security.title)} testId="security-card">
      {restricted && <Notice tone="warn">{t('me.setupFirst')}</Notice>}
      <div aria-live="polite" className="flex flex-col gap-2 empty:hidden">
        {problem && <Notice tone="danger">{problem}</Notice>}
        {done && <Notice tone="ok">{done}</Notice>}
      </div>
      {!restricted && <PasswordBox me={me} onDone={(text) => setDone(text)} />}
      <SecondFactor me={me} codes={codes} onCodes={setCodes} />
      <PasskeysBox me={me} onCodes={setCodes} />
      {!restricted && (
        <>
          <SessionsBox busy={busy} onEverywhere={() => run(() => authApi.logoutOthers(), t('me.devices.endedAll'))} />
          <CheckboxRow
            label={t(mail.title)}
            hint={t(mail.hint)}
            checked={me.profile.notify_login !== false}
            disabled={busy}
            testId="new-sign-in-mail"
            onChange={(on) => void run(async () => setMe(await authApi.newSignInMail(on)))}
          />
          {/* nexdiary's own part comes after the module's (`pageOrder`): the sign-in providers to link. */}
          <ProvidersBox me={me} />
        </>
      )}
      {codes && (
        <FreshCodes
          codes={codes}
          me={me}
          onDone={() => {
            setCodes(null)
            void refresh()
          }}
        />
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
  const changedText = t(changed.text, { day: changed.date ? new Date(changed.date).toLocaleDateString(i18n.language) : '' })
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

/**
 * Two parts of the module's page: the second factor, its state beside the heading ("On"/"Off", `SECOND_FACTOR_STATE`),
 * set up (scan the code, type one code and the password) and remove; then the recovery codes, how many are left, and
 * new ones. A setup that waits for its first code comes back after a reload (`GET /api/auth/totp/setup`). Where the
 * operator requires a second factor, the last one cannot be removed. An account from a provider gives no password;
 * the server takes a sign-in of the last few minutes instead.
 */
function SecondFactor({ me, codes, onCodes }: { me: Me; codes: string[] | null; onCodes: (codes: string[]) => void }) {
  const { t } = useTranslation()
  const { setMe, refresh } = useAuth()
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null)
  const [asking, setAsking] = useState<'disable' | 'renew' | null>(null)
  const [digits, setDigits] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const withPassword = me.sign_in === 'password'
  // The last factor stays while the operator requires one.
  const last = Boolean(me.second_factor_required) && me.passkeys === 0

  useEffect(() => {
    if (me.totp) return
    let live = true
    authApi.totpWaiting().then(
      (held) => {
        if (live && held && held.secret && held.qr_svg) setEnrolment(held)
      },
      () => undefined,
    )
    return () => {
      live = false
    }
  }, [me.totp])

  const factor = pagePart('security', 'secondFactor')
  const recovery = pagePart('security', 'recoveryCodes')
  const state = SECOND_FACTOR_STATE[me.factor_state ?? (me.two_factor ? 'active' : 'none')] ?? SECOND_FACTOR_STATE.none

  const close = () => {
    setEnrolment(null)
    setAsking(null)
    setDigits('')
    setPassword('')
    setProblem(null)
  }

  const act = async (work: () => Promise<void>) => {
    setBusy(true)
    setProblem(null)
    try {
      await work()
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setBusy(false)
    }
  }

  const left = me.two_factor_recovery_left
  return (
    <>
      <Box
        title={t(factor.title)}
        badge={
          <Badge tone={state === SECOND_FACTOR_STATE.active ? 'on' : 'off'} testId="second-factor-state">
            {t(state)}
          </Badge>
        }
        hint={t(factor.hint)}
        testId="second-factor"
        actions={
          !enrolment && !codes ? (
            me.totp ? (
              !last && <AccountButton name="account.totpRemove" onClick={() => setAsking('disable')} />
            ) : (
              <AccountButton name="account.totpSetup" disabled={busy} onClick={() => void act(async () => setEnrolment(await authApi.totpBegin()))} />
            )
          ) : undefined
        }
      >
        {me.totp && last && <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('twofactor.required')}</p>}
        {enrolment ? (
          <form
            className="flex flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault()
              void act(async () => {
                const result = await authApi.totpConfirm(digits.trim(), password)
                close()
                setMe(result.account)
                if (result.recovery_codes) onCodes(result.recovery_codes)
                else await refresh()
              })
            }}
          >
            <p className="m-0 text-sm">{t('account.totpScan')}</p>
            <div className="flex justify-center">
              <img src={'data:image/svg+xml;utf8,' + encodeURIComponent(enrolment.qr_svg)} alt={t('twofactor.qr')} width={176} height={176} className="rounded-[9px] bg-white p-2" />
            </div>
            <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('account.totpKey')}</p>
            <code className="block rounded-[9px] bg-[var(--nexui-field)] px-3 py-2 font-mono text-xs break-all" data-testid="totp-secret">
              {enrolment.secret.replace(/(.{4})/g, '$1 ').trim()}
            </code>
            <Field label={t('account.code')} value={digits} onChange={(event) => setDigits(event.target.value)} autoComplete="one-time-code" autoFocus mono />
            <OwnPassword withPassword={withPassword} value={password} onChange={setPassword} />
            {problem && <Notice tone="danger">{problem}</Notice>}
            <div className="flex flex-wrap gap-2">
              <AccountButton name="cancel" onClick={close}>
                {t('common.cancel')}
              </AccountButton>
              <AccountButton name="confirm" type="submit" disabled={busy || digits.trim().length !== 6 || (withPassword && !password)}>
                {t('twofactor.confirm')}
              </AccountButton>
            </div>
          </form>
        ) : (
          problem && asking === null && <Notice tone="danger">{problem}</Notice>
        )}
      </Box>
      {asking === 'disable' && (
        <ConfirmDialog
          title={t('account.totpRemove')}
          text={t('twofactor.disableText')}
          confirm={confirmOf('account.totpRemove', t('account.totpRemove'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={busy}
          error={problem}
          confirmDisabled={withPassword && !password}
          onCancel={close}
          onConfirm={() =>
            void act(async () => {
              setMe(await authApi.totpDisable(password))
              close()
            })
          }
        >
          <OwnPassword withPassword={withPassword} value={password} onChange={setPassword} />
        </ConfirmDialog>
      )}

      {me.two_factor && (
        <Box
          title={t(recovery.title)}
          badge={<Badge tone={left < LOW_CODES ? 'warn' : 'off'}>{t('account.recoveryLeft', { count: left })}</Badge>}
          hint={t(recovery.hint)}
          testId="recovery-part"
          actions={!codes && <AccountButton name="account.recoveryCodesNew" onClick={() => setAsking('renew')} />}
        >
          {left < LOW_CODES && <Notice tone="warn">{t('twofactor.lowCodes')}</Notice>}
        </Box>
      )}
      {asking === 'renew' && (
        <ConfirmDialog
          title={t('account.recoveryCodesNew')}
          text={t('twofactor.renewText')}
          confirm={confirmOf('account.recoveryCodesNew', t('account.recoveryCodesNew'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={busy}
          error={problem}
          confirmDisabled={withPassword && !password}
          onCancel={close}
          onConfirm={() =>
            void act(async () => {
              const result = await authApi.recoveryCodes(password)
              close()
              setMe(result.account)
              onCodes(result.recovery_codes)
            })
          }
        >
          <OwnPassword withPassword={withPassword} value={password} onChange={setPassword} />
        </ConfirmDialog>
      )}
    </>
  )
}

/** A name for a new passkey from what the browser says about the device; the person may change it. */
function guessName(agent: string): string {
  if (/iPhone/.test(agent)) return 'iPhone'
  if (/iPad/.test(agent)) return 'iPad'
  if (/Android/.test(agent)) return 'Android'
  if (/Windows/.test(agent)) return 'Windows Hello'
  if (/Macintosh|Mac OS X/.test(agent)) return 'Touch ID'
  return 'Passkey'
}

/**
 * "Passkeys": the own ones with when they were made and last used, add one (the password first, then the browser
 * asks), remove one with the password. Shown where passkeys can work at all (a secure context, and the operator allows
 * them); an account that has passkeys sees them in any case, to remove them. Where the server cannot offer them yet (no
 * public address) the hint says who has to act.
 */
function PasskeysBox({ me, onCodes }: { me: Me; onCodes: (codes: string[]) => void }) {
  const { t, i18n } = useTranslation()
  const { refresh } = useAuth()
  const [keys, setKeys] = useState<Passkey[] | null>(null)
  const [asking, setAsking] = useState<{ kind: 'add' } | { kind: 'remove'; key: Passkey } | null>(null)
  const [password, setPassword] = useState('')
  const [label, setLabel] = useState(guessName(navigator.userAgent))
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // The server offers passkeys here (under its public https address, or on localhost).
  const [offered, setOffered] = useState(true)
  const load = useCallback(() => {
    passkeyApi.list().then(setKeys, () => setKeys([]))
  }, [])
  useEffect(load, [load])
  useEffect(() => {
    authApi.methods().then((found) => setOffered(found.passkeys !== false), () => undefined)
  }, [])
  const secure = typeof window !== 'undefined' && window.isSecureContext
  const allowed = me.passkeys_allowed !== false
  if (keys === null) return null
  if (!(secure && allowed) && keys.length === 0) return null
  const withPassword = me.sign_in === 'password'
  const inBrowser = passkeysAvailable()
  // konten 1.1.0 (E49): the server says whether it can add one (``passkeys_can_add``: a public https address, or the
  // page on localhost); the answer of the sign-in methods of before stands in where an older server has no such field.
  const serverCan = me.passkeys_can_add ?? offered
  const canAdd = secure && allowed && inBrowser && serverCan
  const act = async () => {
    if (!asking) return
    setBusy(true)
    setProblem(null)
    try {
      if (asking.kind === 'add') {
        const { options, token } = await passkeyApi.begin(password)
        let credential
        try {
          credential = await createPasskey(options)
        } catch {
          setAsking(null)
          return
        }
        const added = await passkeyApi.add(token, credential, label.trim())
        if (added.recovery_codes) onCodes(added.recovery_codes)
      } else {
        await passkeyApi.remove(asking.key.uid ?? asking.key.id, password)
      }
      setAsking(null)
      setPassword('')
      load()
      await refresh()
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setBusy(false)
    }
  }
  const adding = asking?.kind === 'add'
  const part = pagePart('security', 'passkeys')
  // The browser cannot (no API): nexdiary says that first. Otherwise the module's part says what is missing on the
  // server (``PasskeyAddition``: the public address; an operator with the place to enter it).
  const browserCannot = !inBrowser && secure && allowed
  const addition = (can: boolean) => (
    <PasskeyAddition t={(key, values) => t(key, values)} canAdd={can} operator={me.role === 'operator'} onAdd={() => setAsking({ kind: 'add' })} signInHref="/settings/sign-in" />
  )
  return (
    <Box title={t(part.title)} hint={t(part.hint)} testId="passkeys" actions={canAdd && addition(true)}>
      {keys.length > 0 && (
        <Rows label={t(part.title)}>
          {keys.map((key) => (
            <Row
              key={key.uid ?? key.id}
              icon={Fingerprint}
              name={key.name || t(part.title)}
              detail={t('me.passkeys.meta', {
                since: daysAgo(key.created_at, i18n.language),
                used: key.last_used_at ? ago(key.last_used_at, i18n.language, t('me.justNow')) : t('me.passkeys.never'),
              })}
              action={<AccountButton name="account.passkeyRemove" aria-label={t('me.passkeys.remove', { name: key.name })} onClick={() => setAsking({ kind: 'remove', key })} />}
            />
          ))}
        </Rows>
      )}
      {browserCannot && (
        <p className="m-0 text-xs text-[var(--nexui-text-muted)]" data-testid="passkeys-unavailable">
          {t('me.passkeys.unavailable')}
        </p>
      )}
      {secure && allowed && inBrowser && !serverCan && addition(false)}
      {asking && (
        <ConfirmDialog
          title={adding ? t('account.passkeyAdd') : t('account.passkeyRemove')}
          text={adding ? t('me.passkeys.how') : t('me.passkeys.removeText')}
          confirm={adding ? confirmOf('account.passkeyAdd', t('account.passkeyAdd')) : confirmOf('account.passkeyRemove', t('account.passkeyRemove'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={busy}
          error={problem}
          confirmDisabled={withPassword && !password}
          onCancel={() => {
            setAsking(null)
            setProblem(null)
          }}
          onConfirm={() => void act()}
        >
          {adding && <Field label={t('account.passkeyName')} value={label} onChange={(event) => setLabel(event.target.value)} maxLength={64} />}
          <OwnPassword withPassword={withPassword} value={password} onChange={setPassword} />
        </ConfirmDialog>
      )}
    </Box>
  )
}

/** "Signed-in devices" (`account.sessions`): every browser of the account, this one marked, each signed out alone;
 * under them what "Sign out everywhere else" ends and what stays, and the button. */
function SessionsBox({ onEverywhere, busy = false }: { onEverywhere: () => Promise<unknown>; busy?: boolean }) {
  const { t, i18n } = useTranslation()
  const [rows, setRows] = useState<SignedSession[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const load = useCallback(() => {
    authApi.sessions().then(setRows, () => setRows([]))
  }, [])
  useEffect(load, [load])
  if (rows === null) return null
  const part = pagePart('security', 'sessions')
  return (
    <Box
      title={t(part.title)}
      hint={t(part.hint)}
      testId="sessions"
      actions={<AccountButton name="account.signOutEverywhere" disabled={busy} testId="sign-out-everywhere" onClick={() => void onEverywhere().then(load)} />}
    >
      <Rows label={t(part.title)}>
        {rows.map((row) => {
          const here = row.current ?? row.here
          return (
            <Row
              key={row.uid ?? row.id}
              icon={row.phone ? Smartphone : Laptop}
              name={row.label || row.device}
              badge={here ? <Badge tone="on">{t('account.sessionThis')}</Badge> : undefined}
              detail={t('me.devices.meta', { where: row.network, when: row.last_seen_at ? ago(row.last_seen_at, i18n.language, t('me.justNow')) : t('me.justNow') })}
              action={
                !here && (
                  <AccountButton
                    name="account.sessionSignOut"
                    onClick={() => {
                      setProblem(null)
                      authApi.endSession(row.uid ?? row.id).then(load, (error) => setProblem(problemText(error)))
                    }}
                  />
                )
              }
            />
          )
        })}
      </Rows>
      {problem && <Notice tone="danger">{problem}</Notice>}
    </Box>
  )
}

/**
 * Sign-in providers (nexdiary's own part after the module's): a row per active provider with its state and "Link" or
 * "Unlink". Linking asks for the own password once more, then goes to the provider; the way back lands here with
 * `?linked=<slug>` or `?error=<code>`. An account without a password links nothing more and keeps its last link.
 */
function ProvidersBox({ me }: { me: Me }) {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const [providers, setProviders] = useState<MyProvider[] | null>(null)
  const [linking, setLinking] = useState<MyProvider | null>(null)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [dialogProblem, setDialogProblem] = useState<string | null>(null)
  const [arrived] = useState(params.get('error'))
  const [linked, setLinked] = useState(params.get('linked'))
  const load = useCallback(() => {
    authApi.myProviders().then(setProviders, () => setProviders([]))
  }, [])
  useEffect(load, [load])
  if (!providers || providers.length === 0) return null
  const withPassword = me.sign_in === 'password'
  const linkedCount = providers.filter((entry) => entry.linked).length
  const linkedLabel = linked ? providers.find((entry) => entry.slug === linked)?.label : undefined
  return (
    <Box title={t('oidc.account.title')} hint={withPassword ? t('oidc.account.text') : undefined} testId="my-providers">
      <Rows label={t('oidc.account.title')}>
        {providers.map((entry) => {
          // The last link of an account without a password stays: it would lock the account out.
          const lastLink = !withPassword && entry.linked && linkedCount <= 1
          return (
            <Row
              key={entry.slug}
              icon={KeyRound}
              name={entry.label}
              badge={<Badge tone={entry.linked ? 'on' : 'off'}>{entry.linked ? t('oidc.account.linked') : t('oidc.account.notLinked')}</Badge>}
              note={lastLink ? t('oidc.account.only', { name: entry.label }) : undefined}
              action={
                entry.linked
                  ? !lastLink && (
                      <AccountButton
                        name="oidc.account.unlink"
                        aria-label={`${t('oidc.account.unlink')}: ${entry.label}`}
                        disabled={busy}
                        onClick={() => {
                          setBusy(true)
                          setProblem(null)
                          setLinked(null)
                          authApi
                            .unlink(entry.slug)
                            .then(load, (error) => setProblem(problemText(error)))
                            .finally(() => setBusy(false))
                        }}
                      />
                    )
                  : withPassword && (
                      <AccountButton
                        name="oidc.account.link"
                        aria-label={`${t('oidc.account.link')}: ${entry.label}`}
                        disabled={busy}
                        onClick={() => {
                          setPassword('')
                          setDialogProblem(null)
                          setLinking(entry)
                        }}
                      />
                    )
              }
            />
          )
        })}
      </Rows>
      {arrived && !problem && <Notice tone="danger">{signInErrorText(arrived)}</Notice>}
      {problem && <Notice tone="danger">{problem}</Notice>}
      {linkedLabel && !problem && <Notice tone="ok">{t('me.oidc.linkedNow', { name: linkedLabel })}</Notice>}
      {linking && (
        <ConfirmDialog
          title={`${t('oidc.account.link')}: ${linking.label}`}
          text={t('oidc.account.text')}
          confirm={confirmOf('oidc.account.link', t('oidc.account.link'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={busy}
          error={dialogProblem}
          confirmDisabled={!password}
          onCancel={() => setLinking(null)}
          onConfirm={() => {
            setBusy(true)
            setDialogProblem(null)
            authApi.linkStart(linking.slug, password).then(
              ({ url }) => {
                setLinking(null)
                setBusy(false)
                go(url)
              },
              (error) => {
                setDialogProblem(problemText(error))
                setBusy(false)
              },
            )
          }}
        >
          <Field label={t('account.currentPassword')} value={password} onChange={(event) => setPassword(event.target.value)} type="password" autoComplete="current-password" />
        </ConfirmDialog>
      )}
    </Box>
  )
}
