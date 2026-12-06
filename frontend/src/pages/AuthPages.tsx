/**
 * The pages before signing in, as nexnotes' and nextasks': the first account (with the setup code from the server's
 * log), signing in (username or email and password, then the second factor; a passkey; or a provider's button),
 * setting up the second factor right after the password where the operator asks for one (nexdiary's own step, with the
 * recovery codes shown once), a forgotten password, setting a new password with a link, accepting an invitation, and
 * confirming a new address. Fields, their order and their words come from the shared account module
 * (`vendor/nexkonten`), the look from the shared kit (`vendor/nexui`: `AuthCard`, `Field`, `OrLine`, `TextLink`);
 * every button of the module through `AccountButton` (kind and symbol from `BUTTONS`). Logo, colours and fonts stay
 * nexdiary's.
 *
 * The sign-in providers follow the shared sign-in blueprint (part 04): below the password form the line "or" and a
 * button per active provider in the order of the operator's list; with the password sign-in off only the buttons, and
 * small at the bottom "Sign in as the operator with a password". The code step comes after a provider too, when that
 * provider is not trusted with the second factor (`?step=code`, the server parked the sign-in; `&passkey=1` and
 * `&code=0` as the answer of the password step says them).
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { ApiError, authApi, invitesApi, passkeyApi, type Enrolment, type InviteForm, type Me, type Methods } from '../api/client'
import { AccountButton } from '../components/AccountButton'
import { Wordmark } from '../components/Logo'
import { PasswordConfirmField } from '../components/PasswordConfirm'
import { ProviderButtons } from '../components/ProviderButtons'
import { KeepCodes, RecoveryCodes } from '../components/RecoveryCodes'
import { ThemeSwitcher } from '../components/ThemeSwitcher'
import i18n from '../i18n'
import { errorText, signInErrorText } from '../lib/errors'
import { usePasswordConfirm } from '../lib/passwordConfirm'
import { answerWithPasskey, passkeysAvailable } from '../lib/webauthn'
import { safeNext, useAuth } from '../state/auth'
import {
  DISPLAY_NAME_MAX,
  EMAIL_MAX,
  FIELDS,
  fieldLabel,
  followUsername,
  normalizeUsername,
  PASSWORD_MIN,
  screenFields,
  SETUP_PAGE,
  setupNotes,
  STAY_SIGNED_IN_DEFAULT,
  suggestUsername,
  USERNAME_MAX,
  usernameProblem,
  type ButtonName,
} from '../vendor/nexkonten/konten'
import { AuthCard, Button, Checkbox, Field, Notice, OrLine, TextLink } from '../vendor/nexui'
import { UpdateSetupRow } from '../vendor/nexupdates/UpdateSetupRow'

export function AuthFrame({ title, text, children, wide = false }: { title: string; text?: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex items-center justify-between px-5 py-4">
        <Wordmark size={32} />
        <ThemeSwitcher />
      </header>
      <main className="flex flex-1 items-start justify-center px-4 pt-[6vh] pb-10">
        <AuthCard title={title} subtitle={text} wide={wide}>
          {children}
        </AuthCard>
      </main>
    </div>
  )
}

/** A field of the screens before signing in: the shared kit's `Field` (label joined by `htmlFor`, hints by
 * `aria-describedby`), with the value handed over as text. */
export function AuthField({ label, value, onChange, type = 'text', autoComplete, autoFocus = false, hint, maxLength, name }: {
  label: string
  value: string
  onChange: (value: string) => void
  type?: string
  autoComplete?: string
  autoFocus?: boolean
  hint?: string
  maxLength?: number
  name?: string
}) {
  return (
    <Field
      label={label}
      type={type}
      name={name}
      value={value}
      autoComplete={autoComplete}
      autoFocus={autoFocus}
      maxLength={maxLength || undefined}
      hints={hint ? [hint] : []}
      onChange={(event) => onChange(event.target.value)}
    />
  )
}

/** The one button of a screen, as wide as the card: kind and symbol from the module's table (`BUTTONS`). */
function Primary({ name, children, busy = false }: { name: ButtonName; children: ReactNode; busy?: boolean }) {
  return (
    <AccountButton name={name} type="submit" busy={busy} wide>
      {children}
    </AccountButton>
  )
}

/** A way back or on, as wide as the card. */
function Onward({ to, kind = 'secondary', children }: { to: string; kind?: 'primary' | 'secondary'; children: ReactNode }) {
  const navigate = useNavigate()
  return (
    <Button kind={kind} icon={kind === 'primary' ? 'ArrowRight' : 'ArrowLeft'} wide onClick={() => navigate(to)}>
      {children}
    </Button>
  )
}

/** What went wrong: the server's code with the values its sentence needs ("at least {{minimum}} characters"). */
export type Trouble = { code: string; values?: Record<string, unknown> } | null

/** The refusal as a `Trouble`, values kept. */
// eslint-disable-next-line react-refresh/only-export-components
export function troubleOf(error: unknown): NonNullable<Trouble> {
  return error instanceof ApiError ? { code: error.code, values: error.values } : { code: 'internal_error' }
}

/** A refusal; `returned`: the code came back in the address (`?error=`), where a code of the shared sign-in module
 * speaks only through its own sentence. */
export function Problem({ problem, returned = false }: { problem: Trouble; returned?: boolean }) {
  if (!problem) return null
  return <Notice tone="danger">{returned ? signInErrorText(problem.code) : errorText(problem.code, problem.values)}</Notice>
}

const codeOf = (error: unknown) => troubleOf(error).code

/** The browser said no to a passkey: cancelled, or none there. Anything else is the server's word. */
// eslint-disable-next-line react-refresh/only-export-components
export function passkeyProblem(error: unknown): NonNullable<Trouble> {
  if (error instanceof ApiError) return troubleOf(error)
  if (error instanceof DOMException && (error.name === 'NotAllowedError' || error.name === 'AbortError')) return { code: 'passkey_cancelled' }
  if (error instanceof Error && error.message === 'cancelled') return { code: 'passkey_cancelled' }
  return { code: 'passkey_unsupported' }
}

/** Signs in with a passkey (also in place of the code after the password). */
// eslint-disable-next-line react-refresh/only-export-components
export async function signInWithPasskey(remember: boolean): Promise<Me> {
  const { options } = await passkeyApi.signInBegin()
  const credential = await answerWithPasskey(options)
  return passkeyApi.signIn(credential, remember)
}

/** When the server cannot say which ways in there are: the password only, no button. */
const PASSWORD_ONLY: Methods = { password: true, providers: [], passkeys: false, forgot: false }

/** The ways in, or the password way when the answer fails. */
// eslint-disable-next-line react-refresh/only-export-components
export function waysIn(): Promise<Methods> {
  return authApi.methods().then(
    (methods) => ({ ...methods, providers: Array.isArray(methods.providers) ? methods.providers : [] }),
    () => PASSWORD_ONLY,
  )
}

/** The username field follows the display name until somebody types into it (the shared module's suggestion). */
function useUsername(displayName: string) {
  const [state, setState] = useState({ touched: false, username: '' })
  return {
    username: followUsername(state, displayName),
    setUsername: (value: string) => setState({ touched: true, username: value }),
  }
}

/** The hint of a field of a screen, as the module words it (`screenFields`). */
function hintOf(screen: 'setup' | 'invite' | 'login' | 'forgot' | 'reset', field: string, minimum: number): string | undefined {
  const spec = screenFields(screen).find((entry) => entry.field === field)
  return spec?.hint ? i18n.t(spec.hint, { minimum }) : undefined
}

export function SetupPage() {
  const { t } = useTranslation()
  const { status, setMe } = useAuth()
  const [min, setMin] = useState(PASSWORD_MIN)
  const [name, setName] = useState('')
  const { username, setUsername } = useUsername(name)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const again = usePasswordConfirm(password)
  const [code, setCode] = useState('')
  // "Nach neuen Versionen sehen", ticked by default (updates U1).
  const [updateCheck, setUpdateCheck] = useState(true)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)
  useEffect(() => {
    authApi.setupState().then((state) => setMin(state.min_password || PASSWORD_MIN), () => undefined)
  }, [])
  if (status === 'loading') return null
  if (status !== 'setup') return <Navigate to="/" replace />
  return (
    <AuthFrame title={t(SETUP_PAGE.title)} text={t(SETUP_PAGE.subtitle)}>
      <form
        className="flex flex-col gap-4"
        onSubmit={async (event) => {
          event.preventDefault()
          if (!name.trim()) return setProblem({ code: 'display_name_empty' })
          if (usernameProblem(username)) return setProblem({ code: 'username_invalid' })
          if (password.length < min) return setProblem({ code: 'password_too_short', values: { minimum: min } })
          setProblem(null)
          if (!again.matches()) return
          setBusy(true)
          try {
            setMe(
              await authApi.setup({
                display_name: name.trim(),
                name: normalizeUsername(username),
                email: email.trim(),
                password,
                password_confirm: again.confirm,
                code: code.trim(),
                // The language comes from the browser silently and is changed in the profile (konten: no field).
                language: i18n.language,
                update_check: updateCheck,
              }),
            )
          } catch (error) {
            setProblem(troubleOf(error))
          } finally {
            setBusy(false)
          }
        }}
      >
        <Problem problem={problem} />
        <AuthField label={t(FIELDS.setupCode.label)} value={code} onChange={setCode} autoComplete="off" autoFocus hint={hintOf('setup', 'setupCode', min)} />
        <AuthField label={t(FIELDS.displayName.label)} value={name} onChange={setName} autoComplete="name" maxLength={DISPLAY_NAME_MAX} hint={hintOf('setup', 'displayName', min)} />
        <AuthField label={t(FIELDS.username.label)} value={username} onChange={setUsername} autoComplete="username" maxLength={USERNAME_MAX} hint={hintOf('setup', 'username', min)} />
        <AuthField label={t(FIELDS.email.label)} value={email} onChange={setEmail} type="email" autoComplete="email" maxLength={EMAIL_MAX} hint={hintOf('setup', 'email', min)} />
        <AuthField label={t(FIELDS.newPassword.label)} value={password} onChange={setPassword} type="password" autoComplete="new-password" hint={hintOf('setup', 'newPassword', min)} />
        <PasswordConfirmField value={again.confirm} onChange={again.setConfirm} mismatch={again.mismatch} />
        {/* No word about the second factor under the password unless one is required (konten 0.3.6): the first
            account comes before any switch of the operator. */}
        {setupNotes({ factorRequired: false }).map((note) => (
          <p key={note} className="m-0 text-sm">
            {t(note)}
          </p>
        ))}
        <UpdateSetupRow app="nexdiary" checked={updateCheck} onChange={setUpdateCheck} language={i18n.language} bell={false} devices={false} />
        <Primary name="setupSubmit" busy={busy}>
          {t('auth.setup.submit')}
        </Primary>
      </form>
    </AuthFrame>
  )
}

/** The fields of the sign-in page as the module lays them out; the browser offers passkeys in the first one. */
const LOGIN_FIELDS = screenFields('login', { autoComplete: { login: 'username webauthn' } })

export function LoginPage() {
  const { t } = useTranslation()
  const { status, me, setMe } = useAuth()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [methods, setMethods] = useState<Methods | null>(null)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(STAY_SIGNED_IN_DEFAULT)
  // Back from the provider with a second factor to give: the code step at once.
  const [step, setStep] = useState<'password' | 'code'>(params.get('step') === 'code' ? 'code' : 'password')
  // After the provider the address says what the answer of the password step says (konten 1.4.0): `passkey=1` the
  // account has a passkey, `code=0` the passkey is the only second step and no recovery code is left.
  const [waiting, setWaiting] = useState<{ passkey: boolean; code: boolean }>({ passkey: params.get('passkey') === '1', code: params.get('code') !== '0' })
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(params.get('error') ? { code: params.get('error')! } : null)
  /** The problem shown came back from the provider in the address, not from a request of this page. */
  const [returned, setReturned] = useState(Boolean(params.get('error')))
  // Password sign-in off: the form waits behind "Sign in as the operator with a password".
  const [operatorWay, setOperatorWay] = useState(false)
  /** Without a mail server "Forgot your password?" only says who can help. */
  const [forgotShown, setForgotShown] = useState(false)
  const next = safeNext(params.get('next'))

  useEffect(() => {
    void waysIn().then(setMethods)
  }, [])

  if (status === 'loading') return null
  if (status === 'setup') return <Navigate to="/setup" replace />
  if (status === 'signedIn' && me && (me.session_stage === 'setup' || me.session_stage === 'codes')) return <SecondFactorSetup me={me} next={next} />
  if (status === 'signedIn') return <Navigate to={next} replace />
  // Nothing until the ways in are known: no password form that turns out not to be one.
  if (methods === null) return null

  const passkeys = Boolean(methods.passkeys) && passkeysAvailable()

  const signedIn = async () => {
    const account = await authApi.me()
    setMe(account)
    if (account.session_stage === 'full' || !account.session_stage) navigate(next, { replace: true })
  }

  const submit = async () => {
    if (step === 'password' && !name.trim()) return setProblem({ code: 'login_missing' })
    if (step === 'password' && !password) return setProblem({ code: 'password_missing' })
    setBusy(true)
    setProblem(null)
    setReturned(false)
    try {
      if (step === 'code') await authApi.code(code.trim(), remember)
      else {
        const answer = await authApi.login(name.trim(), password, remember)
        if ('second_factor' in answer) {
          setPassword('')
          setCode('')
          // `code: false`: the passkey is the only second step and no recovery code is left.
          setWaiting({ passkey: answer.passkey, code: answer.code !== false })
          setStep('code')
          return
        }
      }
      await signedIn()
    } catch (error) {
      const found = troubleOf(error)
      setProblem(found)
      if (found.code === 'second_factor_expired' || found.code === 'sign_in_expired') {
        setStep('password')
        setCode('')
      }
    } finally {
      setBusy(false)
    }
  }

  const withPasskey = async () => {
    setBusy(true)
    setProblem(null)
    setReturned(false)
    try {
      await signInWithPasskey(remember)
      await signedIn()
    } catch (error) {
      setProblem(passkeyProblem(error))
    } finally {
      setBusy(false)
    }
  }

  const passkeyButton = <AccountButton name="account.passkeySignIn" wide disabled={busy} onClick={() => void withPasskey()} />

  if (step === 'code') {
    return (
      <AuthFrame title={t('auth.code.title')} text={waiting.code ? t('auth.code.text') : t('account.passkeysHint')}>
        <form
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (code.trim()) void submit()
          }}
        >
          <Problem problem={problem} returned={returned} />
          {waiting.code && (
            <>
              <AuthField label={t('account.code')} value={code} onChange={setCode} autoComplete="one-time-code" autoFocus hint={t('account.codeHint')} />
              <Primary name="codeSubmit" busy={busy}>
                {t('auth.login.submit')}
              </Primary>
            </>
          )}
          {(waiting.passkey || !waiting.code) && passkeys && passkeyButton}
          <div className="text-center">
            <TextLink
              onClick={() => {
                void authApi.cancelCode().catch(() => undefined)
                setStep('password')
                setCode('')
                setProblem(null)
              }}
            >
              {t('auth.code.back')}
            </TextLink>
          </div>
        </form>
      </AuthFrame>
    )
  }

  const providers = methods.providers
  // Password sign-in off and a provider there: the buttons alone, the password form only for the operator.
  const passwordShown = methods.password || providers.length === 0 || operatorWay
  return (
    <AuthFrame title={t('auth.login.title')} text={t('auth.login.text')}>
      {passwordShown ? (
        <form
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            void submit()
          }}
        >
          <Problem problem={problem} returned={returned} />
          {LOGIN_FIELDS.map((spec) =>
            spec.field === 'login' ? (
              <AuthField key={spec.field} label={t(spec.label)} value={name} onChange={setName} autoComplete={spec.autoComplete} autoFocus name="name" maxLength={spec.maxLength} />
            ) : (
              <AuthField key={spec.field} label={t(spec.label)} value={password} onChange={setPassword} type="password" autoComplete={spec.autoComplete} name="password" />
            ),
          )}
          <Checkbox label={t('account.stayIn')} checked={remember} onChange={setRemember} />
          <Primary name="signIn" busy={busy}>
            {t('auth.login.submit')}
          </Primary>
          <div className="text-center">
            {methods.forgot ? (
              <TextLink onClick={() => navigate('/forgot')}>{t('account.forgot')}</TextLink>
            ) : (
              <TextLink onClick={() => setForgotShown(!forgotShown)}>{t('account.forgot')}</TextLink>
            )}
          </div>
          {!methods.forgot && forgotShown && <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('account.forgotNoMail')}</p>}
          {!methods.password && <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('auth.login.passwordOff')}</p>}
        </form>
      ) : (
        <Problem problem={problem} returned={returned} />
      )}
      {passkeys && (
        <>
          {passwordShown && <OrLine>{t('oidc.login.or')}</OrLine>}
          {passkeyButton}
        </>
      )}
      <ProviderButtons providers={providers} next={next} withOr={passwordShown && !passkeys} />
      {!passwordShown && (
        <div className="text-center">
          <TextLink onClick={() => setOperatorWay(true)}>{t('oidc.login.operator')}</TextLink>
        </div>
      )}
    </AuthFrame>
  )
}

/**
 * Right after the password, an account without a second factor sets it up here before it gets anywhere (where the
 * operator asks for one): the QR code and the key for the app, a code to confirm, then the recovery codes, shown once,
 * and "I have them". Only then does the server make the session a full one. nexdiary's own step.
 */
function SecondFactorSetup({ me, next }: { me: Me; next: string }) {
  const { t } = useTranslation()
  const { setMe, signOut } = useAuth()
  const navigate = useNavigate()
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)
  const started = useRef(false)

  useEffect(() => {
    // Once: a second start would draw a new key and the QR code on the page would no longer fit.
    if (started.current) return
    started.current = true
    const work = me.session_stage === 'codes' ? authApi.setupCodes().then((answer) => setCodes(answer.recovery_codes)) : authApi.totpBegin().then(setEnrolment)
    work.catch((error) => setProblem(troubleOf(error)))
  }, [me.session_stage])

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setProblem(null)
    try {
      await work()
    } catch (error) {
      setProblem(troubleOf(error))
    } finally {
      setBusy(false)
    }
  }

  const leave = (
    <div className="text-center">
      <TextLink onClick={() => void signOut()}>{t('auth.setup2fa.leave')}</TextLink>
    </div>
  )

  if (codes)
    return (
      <AuthFrame wide title={t('auth.codes.title')} text={t('auth.codes.text')}>
        <Problem problem={problem} />
        <RecoveryCodes codes={codes} />
        <KeepCodes codes={codes} account={me.name} />
        <AccountButton
          name="done"
          wide
          busy={busy}
          onClick={() =>
            void run(async () => {
              setMe(await authApi.setupDone())
              navigate(next, { replace: true })
            })
          }
        >
          {t('auth.codes.done')}
        </AccountButton>
      </AuthFrame>
    )

  return (
    <AuthFrame wide title={t('auth.setup2fa.title')} text={t('auth.setup2fa.text')}>
      <Problem problem={problem} />
      <div className="grid gap-5 sm:grid-cols-[10rem_1fr]">
        {enrolment ? (
          <img src={'data:image/svg+xml;utf8,' + encodeURIComponent(enrolment.qr_svg)} alt={t('twofactor.qr')} className="h-40 w-40 rounded-[9px] bg-white p-1" />
        ) : (
          <span className="h-40 w-40 rounded-[9px] bg-[var(--nexui-field)]" aria-hidden />
        )}
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            if (!code.trim()) return
            void run(async () => {
              const answer = await authApi.totpConfirm(code.trim())
              setCodes(answer.recovery_codes ?? [])
            })
          }}
        >
          <p className="m-0 text-sm">{t('account.totpScan')}</p>
          <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('account.totpKey')}</p>
          <code className="block rounded-[9px] bg-[var(--nexui-field)] px-3 py-2 font-mono text-xs break-all" data-testid="totp-secret">
            {enrolment ? enrolment.secret.replace(/(.{4})/g, '$1 ').trim() : '…'}
          </code>
          <AuthField label={t('account.code')} value={code} onChange={setCode} autoFocus autoComplete="one-time-code" />
          <Primary name="confirm" busy={busy}>
            {t('twofactor.confirm')}
          </Primary>
        </form>
      </div>
      <p className="m-0 border-t border-solid border-[var(--nexui-line)] pt-4 text-xs text-[var(--nexui-text-muted)]">{t('auth.setup2fa.passkeyLater')}</p>
      {leave}
    </AuthFrame>
  )
}

/**
 * A new account through an invitation, as the shared module lays it out: display name (from the invitation), username
 * (the server's suggestion, then following the display name), the address (from the invitation), the password twice;
 * under it "or" and the providers (the invitation travels along to the provider).
 */
export function InvitePage() {
  const { t } = useTranslation()
  const { token = '' } = useParams()
  const { setMe } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState<InviteForm | null>(null)
  /** Why the link does not hold: run out, or anything else (used, withdrawn, replaced). */
  const [invalid, setInvalid] = useState<'expired' | 'invalid' | null>(null)
  const [methods, setMethods] = useState<Methods | null>(null)
  const [name, setName] = useState<string | null>(null)
  const [username, setUsername] = useState<{ touched: boolean; username: string }>({ touched: false, username: '' })
  const [email, setEmail] = useState<string | null>(null)
  const [password, setPassword] = useState('')
  const again = usePasswordConfirm(password)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)

  useEffect(() => {
    invitesApi.form(token).then(setForm, (error) => setInvalid(codeOf(error) === 'invite_expired' ? 'expired' : 'invalid'))
    void waysIn().then(setMethods)
  }, [token])

  if (invalid) {
    return (
      <AuthFrame title={invalid === 'expired' ? t('auth.invite.expiredTitle') : t('auth.invite.invalidTitle')}>
        <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{invalid === 'expired' ? t('auth.invite.expiredText') : t('auth.invite.invalidText')}</p>
        <Onward to="/login">{t('auth.backToLogin')}</Onward>
      </AuthFrame>
    )
  }
  // The ways in first, as on the sign-in page: no password form that turns out not to be one.
  if (!form || methods === null) return null

  if (form.signed_in_as) {
    // A link for a new account, opened by somebody signed in already: there is nothing to join.
    return (
      <AuthFrame title={t('auth.invite.title')} text={t('auth.invite.haveAccount', { name: form.signed_in_as })}>
        <Onward to="/" kind="primary">
          {t('auth.invite.toApp')}
        </Onward>
      </AuthFrame>
    )
  }

  const shown = name ?? form.display_name ?? ''
  // The suggestion of the server (from the invitation) until the display name is typed, then it follows that.
  const suggested = username.touched ? username.username : name === null ? (form.name ?? '') : suggestUsername(shown)
  const address = email ?? form.email ?? ''
  const min = form.min_password || PASSWORD_MIN
  return (
    <AuthFrame title={t('auth.invite.title')} text={t('auth.invite.text')}>
      {!methods.password && methods.providers.length === 0 && <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t('auth.invite.noWay')}</p>}
      {methods.password && (
        <form
          className="flex flex-col gap-4"
          onSubmit={async (event) => {
            event.preventDefault()
            if (busy) return
            if (!shown.trim()) return setProblem({ code: 'display_name_empty' })
            if (usernameProblem(suggested)) return setProblem({ code: 'username_invalid' })
            if (password.length < min) return setProblem({ code: 'password_too_short', values: { minimum: min } })
            setProblem(null)
            if (!again.matches()) return
            setBusy(true)
            try {
              setMe(
                await invitesApi.accept(token, {
                  display_name: shown.trim(),
                  name: normalizeUsername(suggested),
                  email: address.trim(),
                  password,
                  password_confirm: again.confirm,
                }),
              )
              navigate('/', { replace: true })
            } catch (error) {
              setProblem(troubleOf(error))
            } finally {
              setBusy(false)
            }
          }}
        >
          <Problem problem={problem} />
          <AuthField label={t(FIELDS.displayName.label)} value={shown} onChange={setName} autoComplete="name" autoFocus maxLength={DISPLAY_NAME_MAX} hint={hintOf('invite', 'displayName', min)} />
          <AuthField
            label={t(FIELDS.username.label)}
            value={suggested}
            onChange={(value) => setUsername({ touched: true, username: value })}
            autoComplete="username"
            maxLength={USERNAME_MAX}
            hint={hintOf('invite', 'username', min)}
          />
          <AuthField label={t(FIELDS.email.label)} value={address} onChange={setEmail} type="email" autoComplete="email" maxLength={EMAIL_MAX} hint={hintOf('invite', 'email', min)} />
          <AuthField label={t(FIELDS.newPassword.label)} value={password} onChange={setPassword} type="password" autoComplete="new-password" hint={hintOf('invite', 'newPassword', min)} />
          <PasswordConfirmField value={again.confirm} onChange={again.setConfirm} mismatch={again.mismatch} />
          <Primary name="inviteSubmit" busy={busy}>
            {t('auth.invite.submit')}
          </Primary>
        </form>
      )}
      {/* Through a sign-in provider: the invitation travels along and is the permission for the new account. */}
      <ProviderButtons providers={methods.providers} invite={token} withOr={methods.password} />
    </AuthFrame>
  )
}

/** "Forgot your password?" by mail: the same answer whatever was typed; without a mail server only the sentence of who
 * can help (the operator's link under Accounts). */
export function ForgotPage() {
  const { t } = useTranslation()
  const [methods, setMethods] = useState<Methods | null>(null)
  const [name, setName] = useState('')
  const [sent, setSent] = useState(false)
  // Switched off between the page opening and the request (409 `reset_off`): the same sentence as without mail.
  const [off, setOff] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)
  useEffect(() => {
    void waysIn().then(setMethods)
  }, [])
  if (methods === null) return null
  const back = <Onward to="/login">{t('auth.backToLogin')}</Onward>
  if (!methods.forgot || off) {
    return (
      <AuthFrame title={t('account.forgotTitle')}>
        <p role="status" className="m-0 text-sm text-[var(--nexui-text-muted)]">
          {t('account.forgotNoMail')}
        </p>
        {back}
      </AuthFrame>
    )
  }
  if (sent) {
    return (
      <AuthFrame title={t('account.forgotTitle')}>
        <Notice tone="ok">{t('account.forgotSent')}</Notice>
        {back}
      </AuthFrame>
    )
  }
  return (
    <AuthFrame title={t('account.forgotTitle')}>
      <form
        className="flex flex-col gap-4"
        onSubmit={async (event) => {
          event.preventDefault()
          if (!name.trim()) return setProblem({ code: 'login_missing' })
          setBusy(true)
          setProblem(null)
          try {
            await authApi.forgot(name.trim())
            setSent(true)
          } catch (error) {
            const found = troubleOf(error)
            if (found.code === 'reset_off') setOff(true)
            else setProblem(found)
          } finally {
            setBusy(false)
          }
        }}
      >
        <Problem problem={problem} />
        <AuthField label={t(FIELDS.login.label)} value={name} onChange={setName} autoComplete="username" autoFocus maxLength={EMAIL_MAX} />
        <Primary name="account.forgotSubmit" busy={busy}>
          {t('account.forgotSubmit')}
        </Primary>
      </form>
      {back}
    </AuthFrame>
  )
}

/** A link for a new password (the person's own, the operator's, or the server's emergency command): the person sets
 * a new password themselves, twice; nobody is signed in by it, the second factor stays. */
export function ResetPage() {
  const { t } = useTranslation()
  const { token = '' } = useParams()
  const [state, setState] = useState<{ name: string; display_name: string; min_password: number } | null>(null)
  const [invalid, setInvalid] = useState<'invalid' | 'expired' | null>(null)
  const [password, setPassword] = useState('')
  const again = usePasswordConfirm(password)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)

  useEffect(() => {
    authApi.resetState(token).then(setState, (error) => setInvalid(codeOf(error) === 'reset_expired' ? 'expired' : 'invalid'))
  }, [token])

  if (invalid || done) {
    const key = done ? 'done' : invalid
    return (
      <AuthFrame title={t(`auth.reset.${key}Title`)}>
        <p role="status" className="m-0 text-sm text-[var(--nexui-text-muted)]">
          {t(`auth.reset.${key}Text`)}
        </p>
        <Onward to="/login" kind={done ? 'primary' : 'secondary'}>
          {done ? t('auth.login.submit') : t('auth.backToLogin')}
        </Onward>
      </AuthFrame>
    )
  }
  if (!state) return null
  const min = state.min_password || PASSWORD_MIN
  return (
    <AuthFrame title={t('account.resetTitle')} text={t('auth.reset.text', { name: state.display_name || state.name })}>
      <form
        className="flex flex-col gap-4"
        onSubmit={async (event) => {
          event.preventDefault()
          if (password.length < min) return setProblem({ code: 'password_too_short', values: { minimum: min } })
          setProblem(null)
          if (!again.matches()) return
          setBusy(true)
          try {
            await authApi.reset(token, password, again.confirm)
            setDone(true)
          } catch (error) {
            const found = troubleOf(error)
            if (found.code === 'reset_expired' || found.code === 'reset_invalid') setInvalid(found.code === 'reset_expired' ? 'expired' : 'invalid')
            else setProblem(found)
          } finally {
            setBusy(false)
          }
        }}
      >
        <Problem problem={problem} />
        <AuthField label={t(fieldLabel('reset', 'newPassword'))} value={password} onChange={setPassword} type="password" autoComplete="new-password" autoFocus hint={hintOf('reset', 'newPassword', min)} />
        <PasswordConfirmField value={again.confirm} onChange={again.setConfirm} mismatch={again.mismatch} />
        <Primary name="resetSubmit" busy={busy}>
          {t('auth.reset.submit')}
        </Primary>
      </form>
    </AuthFrame>
  )
}

/**
 * `/email/<token>`: the link from the mail that confirms a new address. Works without being signed in (the link is the
 * proof); it shows the address first and is taken on purpose by the button, not by opening it, so that a program that
 * opens every link of a mail confirms nothing.
 */
export function EmailPage() {
  const { t } = useTranslation()
  const { token = '' } = useParams()
  const [email, setEmail] = useState<string | null>(null)
  const [state, setState] = useState<'open' | 'done' | 'invalid' | 'expired'>('open')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Trouble>(null)
  useEffect(() => {
    authApi.emailLink(token).then(
      (answer) => setEmail(answer.email),
      (error) => setState(codeOf(error) === 'email_link_expired' ? 'expired' : 'invalid'),
    )
  }, [token])
  if (state === 'invalid' || state === 'expired') {
    return (
      <AuthFrame title={t('emailLink.title')}>
        <p role="status" className="m-0 text-sm text-[var(--nexui-text-muted)]">
          {t(state === 'expired' ? 'account.error.email_link_expired' : 'account.error.email_link_invalid')}
        </p>
        <Onward to="/login">{t('auth.backToLogin')}</Onward>
      </AuthFrame>
    )
  }
  if (email === null) return null
  if (state === 'done') {
    return (
      <AuthFrame title={t('emailLink.title')}>
        <Notice tone="ok">{t('account.emailConfirmed')}</Notice>
        <Onward to="/" kind="primary">
          {t('auth.invite.toApp')}
        </Onward>
      </AuthFrame>
    )
  }
  return (
    <AuthFrame title={t('emailLink.title')} text={email}>
      <form
        className="flex flex-col gap-4"
        onSubmit={async (event) => {
          event.preventDefault()
          setBusy(true)
          setProblem(null)
          try {
            await authApi.confirmEmail(token)
            setState('done')
          } catch (error) {
            setProblem(troubleOf(error))
          } finally {
            setBusy(false)
          }
        }}
      >
        <Problem problem={problem} />
        <Primary name="confirm" busy={busy}>
          {t('emailLink.submit')}
        </Primary>
      </form>
    </AuthFrame>
  )
}
