/**
 * The areas of "My account" in the settings, everything personal: Profile and Security as the shared account module
 * lays them out (`PAGES`, konten 0.3.6 and 0.3.7: their parts top to bottom, one under the other, with its headings,
 * hints and buttons; the profile saves display name, username and address with one button, a new username or address
 * asks for the own password first), then nexdiary's own parts after them (`APP_PAGES`: "Sign out" in the profile, the
 * sign-in providers under security). Appearance (colour, light or dark, the layout of "Today" and of the journal, where
 * a phone starts), Writing (the goal, the values, the writing prompts, the templates and taking part in the family
 * question), Reminders (Web Push on this device and the others, when to remind), AI (the own switch, and what the
 * operator set up) and Connections (the own Immich, API tokens for programs) are nexdiary's. Which area shows is chosen
 * by the settings page (`SettingsPage.tsx`).
 */
import { LogOut, Sparkles, UserRound } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

import { aiApi, authApi, type Autowrite, type Me } from '../api/client'
import { AccountButton } from '../components/AccountButton'
import { ApiTokens } from '../components/ApiTokens'
import { Avatar } from '../components/Avatar'
import { changeLanguage, languageOptions, type LanguageOption } from '../i18n'
import { confirmOf } from '../lib/accountButton'
import { providerName } from '../lib/aiProviders'
import { problemText } from '../lib/errors'
import { useAiState } from '../state/ai'
import { useAuth } from '../state/auth'
import { confirmLine, DISPLAY_NAME_MAX, EMAIL_MAX, PAGES, screenFields, USERNAME_MAX } from '../vendor/nexkonten/konten'
import { Box, Card as KitCard, ConfirmDialog, Field, Notice, SelectField } from '../vendor/nexui'
import { pagePart } from './settings/accountPages'
import type { AccountSlug } from './settings/areas'
import { ImmichCard } from './settings/ImmichCards'
import { FamilyCard, GoalCard, JournalCard, LayoutCard, LooksCard, PhoneCard } from './settings/PersonalCards'
import { PromptsCard } from './settings/PromptsCard'
import { RemindersPart } from './settings/PushCards'
import { AccountNotices, SecurityCard } from './settings/SecurityCards'
import { TemplatesCard } from './settings/TemplatesCard'
import { Card, Confirm, Feedback, Segment, Select, Toggle, useAction } from './settings/ui'
import { ValuesCard } from './settings/ValuesCard'

export function AccountArea({ part }: { part: AccountSlug }) {
  const { me } = useAuth()
  if (!me) return null
  switch (part) {
    case 'profil':
      return (
        <>
          <AccountNotices me={me} />
          <ProfileCard me={me} />
          {/* nexdiary's own part after the module's (`pageOrder`): signing out of this browser. */}
          <SignOutCard />
        </>
      )
    case 'sicherheit':
      return (
        <>
          <AccountNotices me={me} />
          <SecurityCard me={me} />
          {/* While the second factor is still to be set up, Security is the only page open: the way out is here too. */}
          {me.second_factor_setup_required && <SignOutCard />}
        </>
      )
    case 'darstellung':
      return (
        <>
          <LooksCard />
          <PhoneCard />
          <LayoutCard />
          <JournalCard />
        </>
      )
    case 'schreiben':
      return (
        <>
          <GoalCard />
          <ValuesCard />
          <PromptsCard />
          <TemplatesCard />
          <FamilyCard />
        </>
      )
    case 'erinnerungen':
      return <RemindersPart me={me} />
    case 'ki':
      return <AiPart me={me} />
    case 'verbindungen':
      return (
        <>
          <ImmichCard />
          <ApiTokens />
        </>
      )
  }
}

/** Signing out of this device: the last card of the profile, where the account menu had it before. */
function SignOutCard() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { signOut } = useAuth()
  return (
    <KitCard id="sign-out" icon={LogOut} title={t('me.signOut.title')} subtitle={t('me.signOut.text')} testId="sign-out-card">
      <div>
        <AccountButton name="signOut" testId="sign-out" onClick={() => void signOut().then(() => navigate('/login', { replace: true }))}>
          {t('me.signOut.button')}
        </AccountButton>
      </div>
    </KitCard>
  )
}

/** "KI beim Schreiben": the own switch, and below it what the operator set up for everybody. */
function AiPart({ me }: { me: Me }) {
  const { t } = useTranslation()
  const { setMe } = useAuth()
  const ai = useAiState()
  const action = useAction()
  const mine = me.profile.ai !== false
  const provider = ai?.provider ?? 'none'
  return (
    <Card icon={Sparkles} title={t('me.ai.title')} text={t('me.ai.text')}>
      <Toggle
        label={t('me.ai.mine')}
        hint={t('me.ai.mineHint')}
        checked={mine}
        onChange={(value) => {
          setMe({ ...me, profile: { ...me.profile, ai: value } })
          void action.run(async () => setMe({ ...me, profile: await authApi.preferences({ ai: value }) })).then(
            (worked) => worked || setMe(me),
          )
        }}
      />
      {me.ai_allowed === false && (
        <p className="mt-4 rounded-xl bg-sheet-2 px-4 py-3 text-sm text-ink-2" role="status" data-ai-not-allowed>
          {t('me.ai.notAllowed')}
        </p>
      )}
      {ai && me.ai_allowed !== false && (
        <div className="mt-4 rounded-xl bg-sheet-2 px-4 py-3 text-sm">
          <p>
            <span className="font-semibold">{t('me.ai.byOperator')}</span> {providerName(provider, t)}
            {provider === 'local' && ai.model && ` (${ai.model})`}
          </p>
          <p className="mt-1 text-ink-2">{t(`server.ai.${provider}Note`)}</p>
        </div>
      )}
      {ai && me.ai_allowed !== false && mine && ai.provider !== 'none' && ai.auto_allowed && <AutoWrite me={me} to={ai.to} model={ai.model} />}
      <Feedback problem={action.problem} />
    </Card>
  )
}

const MORNING_TIMES = Array.from({ length: 16 }, (_, index) => {
  const minutes = 4 * 60 + index * 30
  return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
})
const AUTOWRITE_OFF: Autowrite = { on: false, time: '07:00', length: 'long' }

/**
 * "Automatisch ausformulieren": off from the start, only where the operator opened it. Switching it on asks first and
 * says where the notes go, without a press of a button, every morning; the server wants that confirmation too. The
 * result is a draft that waits for the person, never a page.
 */
export function AutoWrite({ me, to, model }: { me: Me; to: string; model: string }) {
  const { t } = useTranslation()
  const { setMe } = useAuth()
  const action = useAction()
  const [asking, setAsking] = useState(false)
  const choice = me.profile.autowrite ?? AUTOWRITE_OFF
  const keep = (autowrite: Autowrite) => setMe({ ...me, profile: { ...me.profile, autowrite } })
  const change = (next: Partial<Autowrite> & { confirmed?: boolean }) => action.run(async () => keep(await aiApi.autowrite(next)))
  const times = MORNING_TIMES.includes(choice.time) ? MORNING_TIMES : [...MORNING_TIMES, choice.time].sort()
  return (
    <div className="mt-4 border-t border-line pt-4" data-autowrite>
      <Toggle
        label={t('autowrite.title')}
        hint={t('autowrite.hint')}
        checked={choice.on}
        onChange={(on) => (on ? setAsking(true) : void change({ on: false }))}
      />
      {choice.on && (
        <div className="mt-3 flex flex-wrap items-end gap-4">
          <Select label={t('autowrite.time')} value={choice.time} options={times.map((time) => ({ value: time, label: time }))} onChange={(time) => void change({ time })} className="w-36" />
          <div>
            <span className="mb-1 block text-sm font-semibold">{t('autowrite.length')}</span>
            <Segment
              label={t('autowrite.length')}
              value={choice.length}
              options={[
                { value: 'short', label: t('write.lengthShort') },
                { value: 'long', label: t('write.lengthLong') },
              ]}
              onChange={(length) => void change({ length })}
            />
          </div>
        </div>
      )}
      <p className="mt-3 text-xs leading-relaxed text-muted">{t('autowrite.note')}</p>
      <Feedback problem={action.problem} values={action.values} />
      {asking && (
        <Confirm
          title={t('autowrite.confirmTitle')}
          text={to ? t('autowrite.confirmCloud', { to }) : t('autowrite.confirmLocal', { model })}
          confirm={t('autowrite.confirm')}
          onCancel={() => setAsking(false)}
          onConfirm={async () => {
            keep(await aiApi.autowrite({ on: true, confirmed: true }))
            setAsking(false)
          }}
        />
      )}
    </div>
  )
}

/** The hints under a field of the profile, each joined to it by aria-describedby (konten 0.3.7, `screenFields`). */
const PROFILE_FIELDS = screenFields('profile')

/**
 * "Profile" (`PAGES.profile`): the picture ("Upload a profile picture", remove), then display name, username (the
 * former name small under it) and address one under the other with one "Save"; a new username or a new or emptied
 * address asks for the own password first (an account without one: a fresh sign-in at its provider), once for all.
 * An address that waits for its link shows with "Send the link again" and "Withdraw"; the address a provider offers
 * with "Take it" and "No, thanks". Then the language, and the role small at the end.
 */
function ProfileCard({ me }: { me: Me }) {
  const { t, i18n } = useTranslation()
  const { setMe } = useAuth()
  const [name, setName] = useState(me.display_name ?? '')
  const [username, setUsername] = useState(me.name)
  const [email, setEmail] = useState(me.email ?? '')
  const [confirming, setConfirming] = useState<'save' | 'take' | null>(null)
  const [own, setOwn] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [languages, setLanguages] = useState<LanguageOption[]>([])
  useEffect(() => {
    let alive = true
    void languageOptions().then((list) => alive && setLanguages(list))
    return () => {
      alive = false
    }
  }, [])
  const withPassword = me.sign_in === 'password'

  const run = async (work: () => Promise<string | void>, success = '') => {
    setBusy(true)
    setProblem(null)
    setDone(null)
    try {
      const said = await work()
      setDone(said || success || null)
      return true
    } catch (error) {
      setProblem(problemText(error))
      return false
    } finally {
      setBusy(false)
    }
  }

  const hintsOf = (field: 'displayName' | 'username' | 'email') => (PROFILE_FIELDS.find((entry) => entry.field === field)?.hints ?? []).map((key) => t(key))
  const changed = {
    username: username.trim().toLowerCase() !== me.name.toLowerCase(),
    email: email.trim().toLowerCase() !== (me.email ?? '').toLowerCase(),
  }
  const unchanged = name.trim() === (me.display_name ?? '') && !changed.username && !changed.email

  const save = (password: string) =>
    run(async () => {
      const before = me.pending_email ?? ''
      const saved = await authApi.profile({
        display_name: name.trim(),
        ...(changed.username ? { name: username.trim() } : {}),
        // An emptied address is taken away, with the password like a new one.
        ...(changed.email ? { email: email.trim() } : {}),
        ...(password ? { password } : {}),
      })
      setName(saved.display_name ?? '')
      setUsername(saved.name)
      setEmail(saved.email ?? '')
      setMe(saved)
      // With a mail server the new address waits for its link; until then the old one counts.
      if (saved.pending_email && saved.pending_email !== before) return t('account.emailConfirmSent', { email: saved.pending_email })
      if (changed.username) return t('account.usernameChanged', { username: saved.name })
    }, t('me.profile.done'))

  const take = (password: string) =>
    run(async () => {
      const saved = await authApi.takeProviderEmail(password)
      setEmail(saved.email ?? '')
      setMe(saved)
      if (saved.pending_email) return t('account.emailConfirmSent', { email: saved.pending_email })
    }, t('me.profile.emailTaken'))

  const picture = pagePart('profile', 'picture')
  const confirmTitle = confirming === 'take' ? t('account.providerEmailTake') : t(PAGES.profile.saveButton)
  return (
    <KitCard id="profile" icon={UserRound} title={t(PAGES.profile.title)} subtitle={t('me.profile.text')} testId="profile-card">
      <div aria-live="polite" className="flex flex-col gap-2 empty:hidden">
        {problem && <Notice tone="danger">{problem}</Notice>}
        {done && <Notice tone="ok">{done}</Notice>}
      </div>
      <Box
        title={t(picture.title)}
        hint={t(picture.hint)}
        testId="profile-picture"
        actions={
          <>
            <AccountButton
              name="account.pictureUpload"
              accept="image/jpeg,image/png,image/webp,image/gif,image/bmp,image/heic,image/heif,image/avif,.heic,.heif"
              testId="picture"
              disabled={busy}
              onFile={(file) => void run(async () => setMe(await authApi.avatar(file)), t('me.profile.saved'))}
            />
            {me.avatar && <AccountButton name="account.pictureRemove" disabled={busy} onClick={() => void run(async () => setMe(await authApi.removeAvatar()), t('me.profile.removed'))} />}
          </>
        }
      >
        <div className="flex items-center gap-4">
          <Avatar person={me} size={56} />
          <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('me.profile.hint')}</p>
        </div>
      </Box>
      {/* One under the other, also on a wide screen (`layout: 'stacked'`). One button saves display name, username
          and address together, never leaving a field (`PAGES.profile.save`); a new username or address asks for the
          password first (`confirmOnSave`). */}
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          const weighty = PAGES.profile.confirmOnSave.some((field) => changed[field as keyof typeof changed])
          if (weighty) {
            setOwn('')
            return setConfirming('save')
          }
          void save('')
        }}
      >
        <Field label={t(pagePart('profile', 'displayName').title)} value={name} onChange={(event) => setName(event.target.value)} autoComplete="name" maxLength={DISPLAY_NAME_MAX} hints={hintsOf('displayName')} />
        <Field
          label={t(pagePart('profile', 'username').title)}
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          autoComplete="username"
          maxLength={USERNAME_MAX}
          hints={me.former_name ? [...hintsOf('username'), t('account.formerUsername')] : hintsOf('username')}
        />
        <Field label={t(pagePart('profile', 'email').title)} value={email} onChange={(event) => setEmail(event.target.value)} type="email" autoComplete="email" maxLength={EMAIL_MAX} hints={hintsOf('email')} />
        {me.pending_email && (
          <Box
            title={t('account.emailPending', { email: me.pending_email })}
            testId="email-pending"
            actions={
              <>
                <AccountButton name="account.emailResend" disabled={busy} onClick={() => void run(async () => setMe(await authApi.resendEmail()), t('account.emailConfirmSent', { email: me.pending_email }))} />
                <AccountButton name="account.emailWithdraw" disabled={busy} onClick={() => void run(async () => setMe(await authApi.withdrawEmail()))} />
              </>
            }
          />
        )}
        <div>
          <AccountButton name="account.save" type="submit" testId="profile-save" disabled={busy || unchanged}>
            {t(PAGES.profile.saveButton)}
          </AccountButton>
        </div>
      </form>
      {me.provider_email && (
        // An account with a password is only offered the address and takes it like a change of address, with its
        // password; "No, thanks" holds for this address for good.
        <Box
          title={t(pagePart('profile', 'providerEmailOffer').title, { provider: me.provider_email_from || '' })}
          hint={me.provider_email}
          testId="mail-offer"
          actions={
            <>
              <AccountButton
                name="account.providerEmailTake"
                disabled={busy}
                onClick={() => {
                  if (!withPassword) return void take('')
                  setOwn('')
                  setConfirming('take')
                }}
              />
              <AccountButton
                name="account.providerEmailDismiss"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await authApi.declineProviderEmail()
                    setMe(await authApi.me())
                  })
                }
              />
            </>
          }
        />
      )}
      {confirming && (
        <ConfirmDialog
          title={confirmTitle}
          text={t(confirmLine(withPassword))}
          confirm={confirming === 'take' ? confirmOf('account.providerEmailTake', confirmTitle) : confirmOf('account.save', confirmTitle)}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          confirmDisabled={withPassword && !own}
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            const which = confirming
            setConfirming(null)
            void (which === 'take' ? take(own) : save(own))
            setOwn('')
          }}
        >
          {withPassword && <Field label={t('account.currentPassword')} value={own} onChange={(event) => setOwn(event.target.value)} type="password" autoComplete="current-password" />}
        </ConfirmDialog>
      )}
      <SelectField
        label={t(pagePart('profile', 'language').title)}
        value={me.language || i18n.language}
        data-testid="language-select"
        options={languages.map((option) => ({ value: option.code, label: option.name }))}
        onChange={(event) => {
          const code = event.target.value
          void changeLanguage(code)
          // Kept with the account, so the next browser speaks it too.
          void run(async () => setMe(await authApi.language(code)))
        }}
      />
      <p className="m-0 text-xs leading-4 text-[var(--nexui-text-muted)]" data-testid="profile-role">
        {t(pagePart('profile', 'role').title)}: {t(me.role === 'operator' ? 'account.roleOperator' : 'account.roleMember')}
      </p>
    </KitCard>
  )
}
