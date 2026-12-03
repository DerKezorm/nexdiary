/**
 * Server › "Accounts", the operator's list as the shared account module lays it out (konten 0.3.9, `ACCOUNT_LIST`), the
 * same as in nextasks and nextime: one row per account with its picture, name, badges and "username · email", and
 * "Manage" on the right, which opens a dialog with every fact and every act in words (`MANAGE_DIALOG`: change, rights,
 * access, end). No table, no menu of three dots.
 *
 * Everything the list of 0.12.0 could do is in the dialog: the role, taking a provider's link, resetting the second
 * factor, signing out everywhere, blocking and unblocking, deleting, and the link for a new password (also a first one
 * for an account without a password); "AI allowed" and "Immich allowed" are boxes in the group "Rights", saved at once,
 * on the operator's own account too. Deleting names how many diary pages and photos go with it, never what is in them.
 * "Invite" makes the operator's invitation; the open ones are the module's card under the list, expired ones stay until
 * withdrawn. Under them stay nexdiary's own cards (picked by `SettingsPage.tsx`).
 */
import { Mail, Users } from 'lucide-react'
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { accountsApi, invitesApi, oidcAdminApi, type AccountRow, type FactorResetOverview, type Invite } from '../../api/client'
import { AccountButton } from '../../components/AccountButton'
import { confirmOf } from '../../lib/accountButton'
import { copyText } from '../../lib/copy'
import { dayTime } from '../../lib/dates'
import { useAuth } from '../../state/auth'
import {
  ACCOUNT_LIST,
  accountBadges,
  accountCount,
  accountFacts,
  accountLine,
  accountName,
  accountPicture,
  confirmLine,
  DELETE_DAYS,
  DISPLAY_NAME_MAX,
  FACTOR_RESET_DEFAULTS,
  factorResetParts,
  INVITE_DIALOG,
  inviteFields,
  inviteRow,
  linkSubmit,
  MANAGE_CONFIRM,
  MANAGE_DIALOG,
  manageGroups,
  OPEN_INVITES,
  RESET_DAYS,
  RESET_LINK_DIALOG,
  removeLines,
  STORAGE_LIMIT_DIALOG,
  STORAGE_LIMIT_UNIT,
  storageFact,
  USERNAME_MAX,
  type AccountAction,
  type BadgeShown,
  type ListedAccount,
  type ListedInvite,
} from '../../vendor/nexkonten/konten'
import { Avatar, Badge, Button, ButtonGroup, Buttons, Card, CheckboxRow, ConfirmDialog, Dialog, Facts, Field, formatDay, Notice, Row, Rows, SelectField, type IconName } from '../../vendor/nexui'
import { formatBytes } from '../../lib/bytes'
import { AccountDevicesPart } from '../../vendor/nexgeraete'
import { DEVICES_BASE, deviceRequest } from './deviceRequest'
import { APP_CAPS, listedOf, manageActions, PERMISSIONS, type Permission } from './accountList'
import { Outcome as Feedback, useAction } from './kitParts'

/** A day in the list in the form of all nex apps ("25.11.2026", E65). */
function day(value: string, lang: string): string {
  return formatDay(value, lang)
}

/** The badges of a row or an invitation, in the kit's look; a day in nexdiary's way of writing it. */
function Badges({ shown }: { shown: BadgeShown[] }) {
  const { t, i18n } = useTranslation()
  return (
    <>
      {shown.map((badge, index) => (
        <Badge key={`${badge.badge}-${index}`} tone={badge.tone}>
          {badge.label ?? t(badge.text, badge.date ? { day: day(badge.date, i18n.language) } : undefined)}
        </Badge>
      ))}
    </>
  )
}

/** The picture of an account: its own, else the letter on the hue of its name (the same on server and iPhone). */
function Picture({ row, size }: { row: ListedAccount; size: 32 | 48 }) {
  const picture = accountPicture(row)
  return <Avatar src={picture.src} letter={picture.letter} hue={picture.hue} size={size} />
}

export function AccountsTab() {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [rows, setRows] = useState<AccountRow[] | null>(null)
  const [invites, setInvites] = useState<Invite[]>([])
  const [inviting, setInviting] = useState(false)
  const [managing, setManaging] = useState<number | null>(null)
  const [withdrawing, setWithdrawing] = useState<Invite | null>(null)
  const action = useAction()

  const load = useCallback(() => {
    accountsApi.list().then((list) => setRows(Array.isArray(list) ? list : []), () => setRows([]))
    invitesApi.list().then((list) => setInvites(Array.isArray(list) ? list : []), () => undefined)
  }, [])
  useEffect(load, [load])

  if (!rows || !me) return null
  // The operator's own account first, the others as the server orders them.
  const ordered = [...rows.filter((row) => row.id === me.id), ...rows.filter((row) => row.id !== me.id)]
  const listed = ordered.map((row) => listedOf(row, me.id))
  const open = managing === null ? null : (ordered.find((row) => row.id === managing) ?? null)

  /** A box of "Rights": the row changes at once, the server confirms; a refusal brings the list back. */
  const permit = (row: AccountRow, name: Permission, allowed: boolean) => {
    setRows((current) => (current ?? []).map((item) => (item.id === row.id ? { ...item, [name]: allowed } : item)))
    void action.run(async () => {
      try {
        await accountsApi.permissions(row.id, { [name]: allowed })
      } catch (error) {
        load()
        throw error
      }
    })
  }

  return (
    <div className="space-y-5">
      <Card id="accounts" icon={Users} title={t(ACCOUNT_LIST.title)} subtitle={t(ACCOUNT_LIST.subtitle, { count: accountCount(listed) })} testId="account-list">
        <div>
          <AccountButton name="account.invite" testId="invite-open" onClick={() => setInviting(true)} />
        </div>
        <Rows label={t(ACCOUNT_LIST.title)} testId="account-rows">
          {listed.map((row) => (
            <Row
              key={row.id}
              testId={`account-row-${row.username}`}
              lead={<Picture row={row} size={32} />}
              name={accountName(row)}
              badge={<Badges shown={accountBadges(row)} />}
              sub={accountLine(row)}
              action={
                <AccountButton name="account.manage" aria-label={t(ACCOUNT_LIST.manageLabel, { name: accountName(row) })} testId="account-manage" onClick={() => setManaging(Number(row.id))}>
                  {t(ACCOUNT_LIST.manage)}
                </AccountButton>
              }
            />
          ))}
        </Rows>
        <Feedback problem={action.problem} done={action.done} values={action.values} />
      </Card>

      {invites.length > 0 && (
        <Card id="open-invites" icon={Mail} title={t(OPEN_INVITES.title)} testId="open-invites">
          <Rows label={t(OPEN_INVITES.title)}>
            {invites.map((invite) => {
              const shown = inviteRow(inviteOf(invite))
              return (
                <Row
                  key={invite.id}
                  testId="invite-row"
                  icon={Mail}
                  name={shown.name || t(shown.nameText)}
                  badge={<Badges shown={shown.badges} />}
                  sub={shown.sub || undefined}
                  action={<AccountButton name="account.inviteWithdraw" onClick={() => setWithdrawing(invite)} />}
                />
              )
            })}
          </Rows>
        </Card>
      )}

      {open && (
        <ManageDialog
          row={open}
          ownId={me.id}
          operatorHasPassword={me.sign_in === 'password'}
          mailLinks={Boolean(me.mail_links)}
          onPermit={(name, allowed) => permit(open, name, allowed)}
          onClose={() => setManaging(null)}
          onChanged={load}
          onGone={() => {
            setManaging(null)
            load()
          }}
        />
      )}
      {inviting && <InviteDialog mailLinks={Boolean(me.mail_links)} onClose={() => setInviting(false)} onMade={load} />}
      {withdrawing && (
        <ConfirmDialog
          title={t('account.inviteWithdraw')}
          text={t(MANAGE_CONFIRM['account.inviteWithdraw'].text)}
          confirm={confirmOf('account.inviteWithdraw', t('account.inviteWithdraw'))}
          cancel={t('common.cancel')}
          closeLabel={t('common.close')}
          busy={action.busy}
          testId="invite-withdraw"
          onCancel={() => setWithdrawing(null)}
          onConfirm={() =>
            void action.run(async () => {
              await invitesApi.withdraw(withdrawing.id)
              setWithdrawing(null)
              load()
            })
          }
        />
      )}
    </div>
  )
}

/** An invitation of nexdiary's answer as the module's list knows it. */
function inviteOf(invite: Invite): ListedInvite {
  return { id: invite.id, displayName: invite.display_name ?? '', email: invite.email, expiresAt: invite.expires_at, expired: invite.expired }
}

/** An act of the dialog waiting for its confirmation, with what a reset of the second factor would take, or what
 * deleting would take (numbers only). */
type Pending = { action: Extract<AccountAction, { type: 'button' }>; overview?: FactorResetOverview | null; counts?: { pages: number; photos: number } | null }

/** The dialog "Manage" (`MANAGE_DIALOG`): the head with picture, name, badges and line; the facts; then the groups with
 * their buttons in words and the boxes of "Rights". Each act asks as `MANAGE_CONFIRM` says. */
function ManageDialog({ row, ownId, operatorHasPassword, mailLinks, onPermit, onClose, onChanged, onGone }: {
  row: AccountRow
  ownId: number
  operatorHasPassword: boolean
  mailLinks: boolean
  onPermit: (name: Permission, allowed: boolean) => void
  onClose: () => void
  onChanged: () => void
  onGone: () => void
}) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const listed = listedOf(row, ownId)
  const name = accountName(listed)
  const action = useAction()
  const [pending, setPending] = useState<Pending | null>(null)
  const [naming, setNaming] = useState<'name' | 'display_name' | null>(null)
  const [resetting, setResetting] = useState(false)

  const facts = accountFacts(listed, APP_CAPS.storageLimit ? [storageFact(listed, (bytes) => formatBytes(bytes, lang))] : []).map((fact) => ({
    label: t(fact.label),
    value: (
      <>
        {fact.raw ?? (fact.date ? dayTime(fact.date, lang) : fact.text ? t(fact.text, fact.values) : '')}
        {fact.state && <span className="text-[var(--nexui-text-muted)]"> · {t(fact.state)}</span>}
      </>
    ),
    note: fact.note ? t(fact.note) : undefined,
    testId: `fact-${fact.fact}`,
  }))
  const groups = manageGroups(manageActions(listed))
  const [limiting, setLimiting] = useState(false)

  const start = (act: Extract<AccountAction, { type: 'button' }>) => {
    const base = act.name.split(':')[0]
    if (base === 'account.changeUsername') return setNaming('name')
    if (base === 'account.changeDisplayName') return setNaming('display_name')
    if (base === 'account.resetLink') return setResetting(true)
    if (base === 'account.storageLimit') return setLimiting(true)
    if (base === 'account.factorReset') {
      return void accountsApi.resetOverview(row.id).then(
        (overview) => setPending({ action: act, overview }),
        () => setPending({ action: act, overview: null }),
      )
    }
    if (base === 'account.remove') {
      return void accountsApi.removeCounts(row.id).then(
        (counts) => setPending({ action: act, counts }),
        () => setPending({ action: act, counts: null }),
      )
    }
    setPending({ action: act })
  }

  return (
    <>
      <Dialog title={t(MANAGE_DIALOG.title, { name })} onClose={onClose} closeLabel={t('common.close')} testId="manage-dialog">
        <div className="flex flex-col gap-4">
          <Rows>
            <Row lead={<Picture row={listed} size={48} />} name={name} badge={<Badges shown={accountBadges(listed)} />} sub={accountLine(listed)} />
          </Rows>
          <Facts items={facts} label={t(MANAGE_DIALOG.title, { name })} testId="manage-facts" />
          {/* Its iPhones and iPads: how many, which, last seen, "Geräte trennen" (the shared module geraete, G28). */}
          <AccountDevicesPart request={deviceRequest} base={DEVICES_BASE} accountId={row.id} name={name} blocked={Boolean(listed.blocked || listed.deletedAt)} language={lang} />
          {groups.map((group) => (
            <ButtonGroup key={group.group} title={t(group.title)} layout={group.layout} testId={`manage-${group.group}`}>
              {group.actions.map((act) =>
                act.type === 'button' ? (
                  <Button key={act.name} kind={act.kind} icon={act.icon as IconName} disabled={action.busy} onClick={() => start(act)} testId={`manage-${act.name}`}>
                    {t(act.label, act.values)}
                  </Button>
                ) : (
                  <CheckboxRow
                    key={act.name}
                    label={t(act.label)}
                    hint={act.hint ? t(act.hint) : undefined}
                    checked={act.checked}
                    testId={`manage-${act.name}`}
                    onChange={(checked) => act.right && onPermit(PERMISSIONS[act.right as keyof typeof PERMISSIONS], checked)}
                  />
                ),
              )}
            </ButtonGroup>
          ))}
          <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('server.permissionsHint')}</p>
          <Feedback problem={action.problem} done={action.done} values={action.values} />
        </div>
      </Dialog>
      {pending && (
        <ConfirmAct
          row={row}
          name={name}
          pending={pending}
          operatorHasPassword={operatorHasPassword}
          onCancel={() => setPending(null)}
          onDone={(gone) => {
            setPending(null)
            if (gone) onGone()
            else onChanged()
          }}
        />
      )}
      {naming && <NameDialog row={row} field={naming} operatorHasPassword={operatorHasPassword} onClose={() => setNaming(null)} onSaved={onChanged} />}
      {limiting && <StorageLimitDialog row={listed} operatorHasPassword={operatorHasPassword} onClose={() => setLimiting(false)} onSaved={onChanged} />}
      {resetting && <ResetLinkDialog row={row} name={name} mailLinks={mailLinks} operatorHasPassword={operatorHasPassword} onClose={() => setResetting(false)} />}
    </>
  )
}

/** The question of one act: the act's own words, kind and symbol on the confirming button, the module's sentence
 * (`MANAGE_CONFIRM`), for deleting how many diary pages and photos go with it and that it cannot be undone
 * (`removeLines`), for the reset of the second factor its parts (`factorResetParts`); with the operator's own password
 * where it asks for one (`confirmLine`; an operator without one signs in fresh at the provider instead). */
function ConfirmAct({ row, name, pending, operatorHasPassword, onCancel, onDone }: {
  row: AccountRow
  name: string
  pending: Pending
  operatorHasPassword: boolean
  onCancel: () => void
  onDone: (gone: boolean) => void
}) {
  const { t } = useTranslation()
  const [password, setPassword] = useState('')
  const [disconnect, setDisconnect] = useState<boolean>(FACTOR_RESET_DEFAULTS.factorResetDevices)
  const [removePasskeys, setRemovePasskeys] = useState<boolean>(FACTOR_RESET_DEFAULTS.factorResetPasskeys)
  const action = useAction()
  const act = pending.action
  const base = act.name.split(':')[0] as keyof typeof MANAGE_CONFIRM
  const spec = MANAGE_CONFIRM[base]
  const asksPassword = (spec?.confirm ?? 'password') === 'password'
  const values = { name, provider: act.values?.provider ?? '', email: row.email, app: 'nexdiary' }
  const passkeys = pending.overview?.passkeys ?? []

  const lines: ReactNode[] = []
  if (spec?.text && base !== 'account.factorReset') {
    lines.push(
      <p key="text" className="m-0 text-sm">
        {t(spec.text, values)}
      </p>,
    )
  }
  if (base === 'account.remove') {
    if (pending.counts) {
      lines.push(
        <p key="counts" className="m-0 text-sm" data-testid="remove-counts">
          {t('server.removeCounts', { pages: t('server.removePages', { count: pending.counts.pages }), photos: t('server.removePhotos', { count: pending.counts.photos }) })}
        </p>,
      )
    }
    for (const line of removeLines(APP_CAPS)) {
      lines.push(
        <p key={line} className="m-0 text-sm">
          {t(line, { count: DELETE_DAYS })}
        </p>,
      )
    }
  }
  if (base === 'account.factorReset') {
    for (const part of factorResetParts({ passkeys })) {
      if (part === 'factorResetHint') lines.push(<p key={part} className="m-0 text-sm">{t('account.factorResetHint')}</p>)
      if (part === 'passkeys') {
        lines.push(
          <p key={part} className="m-0 text-sm">
            {t('account.passkeys')}: {passkeys.map((key) => key.name).join(', ')}
          </p>,
        )
      }
      if (part === 'factorResetPasskeys') lines.push(<CheckboxRow key={part} label={t('account.factorResetPasskeys')} checked={removePasskeys} onChange={setRemovePasskeys} />)
      if (part === 'factorResetDevices') lines.push(<CheckboxRow key={part} label={t('account.factorResetDevices')} checked={disconnect} onChange={setDisconnect} />)
    }
  }
  if (asksPassword) {
    lines.push(
      <p key="confirm" className="m-0 text-sm text-[var(--nexui-text-muted)]">
        {t(confirmLine(operatorHasPassword))}
      </p>,
    )
  }

  return (
    <ConfirmDialog
      title={t(act.label, act.values)}
      confirm={confirmOf(act.button, t(act.label, act.values))}
      cancel={t('common.cancel')}
      closeLabel={t('common.close')}
      busy={action.busy}
      confirmDisabled={asksPassword && operatorHasPassword && !password}
      testId="manage-confirm"
      onCancel={onCancel}
      onConfirm={() =>
        void action.run(async () => {
          const gone = false
          if (base === 'account.makeOperator') await accountsApi.role(row.id, 'operator', password)
          if (base === 'account.makeMember') await accountsApi.role(row.id, 'member', password)
          if (base === 'account.emailRemove') await accountsApi.removeEmail(row.id, password)
          if (base === 'account.factorReset') await accountsApi.resetSecondFactor(row.id, password, disconnect, removePasskeys && passkeys.length > 0)
          if (base === 'account.signOutAccount') await accountsApi.signOut(row.id)
          if (base === 'account.unlinkProvider' && act.provider) await oidcAdminApi.unlinkAccount(row.id, Number(act.provider.id), password)
          if (base === 'account.block') await accountsApi.block(row.id, password)
          if (base === 'account.unblock') await accountsApi.unblock(row.id, password)
          // Deleted, the account stays in the list for 30 days, with "Zurückholen" (konten 1.1.0).
          if (base === 'account.remove') await accountsApi.remove(row.id, password)
          if (base === 'account.restore') await accountsApi.restore(row.id, password)
          onDone(gone)
        })
      }
    >
      {lines}
      {asksPassword && operatorHasPassword && (
        <Field label={t('account.currentPassword')} type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} />
      )}
      <Feedback problem={action.problem} values={action.values} />
    </ConfirmDialog>
  )
}

/** "Change display name" or "Change username" (the module's fields and hints), with the operator's own password. */
function NameDialog({ row, field, operatorHasPassword, onClose, onSaved }: {
  row: AccountRow
  field: 'name' | 'display_name'
  operatorHasPassword: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [value, setValue] = useState(field === 'name' ? row.name : (row.display_name ?? ''))
  const [own, setOwn] = useState('')
  const action = useAction()
  const title = field === 'name' ? t('account.changeUsername') : t('account.changeDisplayName')
  return (
    <Dialog title={title} onClose={onClose} closeLabel={t('common.close')} testId="name-dialog">
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          void action.run(async () => {
            if (field === 'name') await accountsApi.rename(row.id, value.trim(), own)
            else await accountsApi.displayName(row.id, value.trim(), own)
            onSaved()
            onClose()
          })
        }}
      >
        {field === 'name' && <p className="m-0 text-sm">{t('account.askChangeUsername', { name: row.display_name || row.name })}</p>}
        <Field
          label={field === 'name' ? t('account.username') : t('account.displayName')}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          maxLength={field === 'name' ? USERNAME_MAX : DISPLAY_NAME_MAX}
          hints={[field === 'name' ? t('account.usernameRules') : t('account.displayNameHint')]}
        />
        <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t(confirmLine(operatorHasPassword))}</p>
        {operatorHasPassword && <Field label={t('account.currentPassword')} type="password" autoComplete="current-password" value={own} onChange={(event) => setOwn(event.target.value)} />}
        <Feedback problem={action.problem} values={action.values} />
        <div className="flex flex-wrap justify-end gap-2">
          <AccountButton name="cancel" onClick={onClose}>
            {t('common.cancel')}
          </AccountButton>
          <AccountButton name="account.save" type="submit" disabled={action.busy || (operatorHasPassword && !own) || (field === 'name' && !value.trim())} />
        </div>
      </form>
    </Dialog>
  )
}

/** A link to hand on: the field to read it in and the button that copies it. */
function CopyField({ value, label, hint }: { value: string; label: string; hint?: string }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  return (
    <div className="flex items-end gap-2">
      <div className="min-w-0 flex-1">
        <Field label={label} value={value} readOnly mono hints={hint ? [hint] : undefined} onFocus={(event) => event.target.select()} />
      </div>
      <AccountButton name="copy" onClick={() => void copyText(value).then(setCopied)}>
        {copied ? t('common.copied') : t('common.copy')}
      </AccountButton>
    </div>
  )
}

/** "Link for a new password" (`RESET_LINK_DIALOG`): the operator never sets another account's password; with mail
 * (a mail server and the public address) and an address that counts the link goes there, else it shows once to hand
 * on. Also for a blocked account (the block stays), and the first password of an account without one. */
function ResetLinkDialog({ row, name, mailLinks, operatorHasPassword, onClose }: {
  row: AccountRow
  name: string
  mailLinks: boolean
  operatorHasPassword: boolean
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [days, setDays] = useState(String(RESET_LINK_DIALOG.days.default))
  const [own, setOwn] = useState('')
  const [link, setLink] = useState<string | null>(null)
  const [sent, setSent] = useState<string | null>(null)
  const action = useAction()
  const sends = mailLinks && Boolean(row.email) && row.email_confirmed !== false
  return (
    <Dialog title={t(RESET_LINK_DIALOG.title)} onClose={onClose} closeLabel={t('common.close')} testId="reset-link-dialog">
      {sent !== null ? (
        <div className="flex flex-col gap-3" data-testid="reset-link">
          <Notice tone="ok">{t(RESET_LINK_DIALOG.sent, { email: sent, name })}</Notice>
          <div className="flex justify-end">
            <AccountButton name="done" onClick={onClose}>
              {t('common.done')}
            </AccountButton>
          </div>
        </div>
      ) : link ? (
        <div className="flex flex-col gap-3" data-testid="reset-link">
          <p className="m-0 text-sm">{t(RESET_LINK_DIALOG.shown, { name })}</p>
          <CopyField value={link} label={t(RESET_LINK_DIALOG.title)} />
          <div className="flex justify-end">
            <AccountButton name="done" onClick={onClose}>
              {t('common.done')}
            </AccountButton>
          </div>
        </div>
      ) : (
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => {
              const answer = await accountsApi.resetLink(row.id, Number(days), sends, own)
              if (answer.sent) setSent(answer.email ?? row.email)
              else setLink(answer.link ?? '')
            })
          }}
        >
          <p className="m-0 text-sm">{t(RESET_LINK_DIALOG.text, { name })}</p>
          <SelectField
            label={t(RESET_LINK_DIALOG.days.label)}
            value={days}
            onChange={(event) => setDays(event.target.value)}
            options={RESET_DAYS.map((value) => ({ value: String(value), label: t('account.days', { count: value }) }))}
          />
          <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t(confirmLine(operatorHasPassword))}</p>
          {operatorHasPassword && <Field label={t('account.currentPassword')} type="password" autoComplete="current-password" value={own} onChange={(event) => setOwn(event.target.value)} />}
          <Feedback problem={action.problem} values={action.values} />
          <div className="flex flex-wrap justify-end gap-2">
            <AccountButton name="cancel" onClick={onClose}>
              {t('common.cancel')}
            </AccountButton>
            <AccountButton name={linkSubmit(sends)} type="submit" disabled={action.busy || (operatorHasPassword && !own)} />
          </div>
        </form>
      )}
    </Dialog>
  )
}

/** "Invite a person" (`INVITE_DIALOG`): the address, the display name, how long it holds, "Send by mail" only with mail
 * (a mail server and the public address) and an address; afterwards always the link to copy. No username: the person
 * picks it. No role either: an invitation makes a member (the operator makes somebody operator in "Manage"). */
function InviteDialog({ mailLinks, onClose, onMade }: { mailLinks: boolean; onClose: () => void; onMade: () => void }) {
  const { t, i18n } = useTranslation()
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [days, setDays] = useState(String(INVITE_DIALOG.days.default))
  const [send, setSend] = useState(true)
  const [made, setMade] = useState<{ link: string; sent: boolean; email: string; expires: string } | null>(null)
  const action = useAction()
  const fields = inviteFields({ ...APP_CAPS, roles: false }, { mailServer: mailLinks, email })
  const sends = fields.includes('sendMail') && send
  return (
    <Dialog title={t(INVITE_DIALOG.title)} onClose={onClose} closeLabel={t('common.close')} testId="invite-dialog">
      {made ? (
        <div className="flex flex-col gap-3">
          {made.sent && (
            <Notice tone="ok" testId="invite-sent">
              {t(INVITE_DIALOG.done.sent, { email: made.email })}
            </Notice>
          )}
          <CopyField value={made.link} label={t(INVITE_DIALOG.done.link)} hint={t(INVITE_DIALOG.done.linkHint, { day: day(made.expires, i18n.language) })} />
          <div className="flex justify-end">
            <AccountButton name="done" onClick={onClose}>
              {t('common.done')}
            </AccountButton>
          </div>
        </div>
      ) : (
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => {
              const answer = await invitesApi.make({ email: email.trim(), display_name: displayName.trim(), days: Number(days), send: sends })
              setMade({ link: answer.link, sent: answer.sent, email: email.trim(), expires: answer.expires_at })
              onMade()
            })
          }}
        >
          {fields.includes('email') && <Field label={t('account.email')} type="email" value={email} onChange={(event) => setEmail(event.target.value)} hints={[t(INVITE_DIALOG.emailHint)]} />}
          {fields.includes('displayName') && <Field label={t('account.displayName')} value={displayName} onChange={(event) => setDisplayName(event.target.value)} maxLength={DISPLAY_NAME_MAX} />}
          {fields.includes('days') && (
            <SelectField
              label={t(INVITE_DIALOG.days.label)}
              value={days}
              onChange={(event) => setDays(event.target.value)}
              options={INVITE_DIALOG.days.options.map((value) => ({ value: String(value), label: t('account.days', { count: value }) }))}
            />
          )}
          {fields.includes('sendMail') && <CheckboxRow label={t(INVITE_DIALOG.sendMail)} checked={send} onChange={setSend} />}
          {!mailLinks && <p className="m-0 text-xs text-[var(--nexui-text-muted)]">{t('mail.noServer')}</p>}
          <Feedback problem={action.problem} values={action.values} />
          <div className="flex flex-wrap justify-end gap-2">
            <AccountButton name="cancel" onClick={onClose}>
              {t('common.cancel')}
            </AccountButton>
            <AccountButton name={linkSubmit(sends)} type="submit" testId="invite-submit" disabled={action.busy} />
          </div>
        </form>
      )}
    </Dialog>
  )
}

/** "Speichergrenze" of the account module (konten 1.1.0, `STORAGE_LIMIT_DIALOG`): the limit in GB with what the account
 * uses under it, "Grenze entfernen" while it has one, nexdiary's sentence of what the limit stops; with the operator's
 * own password. */
function StorageLimitDialog({ row, operatorHasPassword, onClose, onSaved }: {
  row: ListedAccount
  operatorHasPassword: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const { t, i18n } = useTranslation()
  const [gb, setGb] = useState(row.storageLimit ? String(Math.round((row.storageLimit / STORAGE_LIMIT_UNIT) * 100) / 100) : '')
  const [own, setOwn] = useState('')
  const action = useAction()
  const name = accountName(row)
  const save = (limit: number | null) =>
    void action.run(async () => {
      await accountsApi.storageLimit(Number(row.id), limit, own)
      onSaved()
      onClose()
    })
  const typed = Number(gb.replace(',', '.'))
  const valid = gb.trim() !== '' && Number.isFinite(typed) && typed >= 0
  return (
    <Dialog title={t(STORAGE_LIMIT_DIALOG.title, { name })} onClose={onClose} closeLabel={t('common.close')} testId="storage-limit-dialog">
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          if (valid) save(Math.round(typed * STORAGE_LIMIT_UNIT))
        }}
      >
        <p className="m-0 text-sm text-[var(--nexui-text-muted)]">{t('server.storageLimitText')}</p>
        <Field
          label={t(STORAGE_LIMIT_DIALOG.field)}
          type="number"
          min={0}
          step="0.1"
          value={gb}
          onChange={(event) => setGb(event.target.value)}
          hints={[t(STORAGE_LIMIT_DIALOG.used, { used: formatBytes(row.storageUsed ?? 0, i18n.language) })]}
        />
        {operatorHasPassword && <Field label={t('account.currentPassword')} type="password" autoComplete="current-password" value={own} onChange={(event) => setOwn(event.target.value)} />}
        <Feedback problem={action.problem} values={action.values} />
        <Buttons end>
          {row.storageLimit != null && (
            <Button kind="danger" icon="Trash2" disabled={action.busy || (operatorHasPassword && !own)} onClick={() => save(null)} testId="storage-limit-remove">
              {t(STORAGE_LIMIT_DIALOG.remove)}
            </Button>
          )}
          <Button kind="primary" icon="Check" type="submit" busy={action.busy} disabled={!valid || (operatorHasPassword && !own)} testId="storage-limit-save">
            {t(STORAGE_LIMIT_DIALOG.save)}
          </Button>
        </Buttons>
      </form>
    </Dialog>
  )
}
