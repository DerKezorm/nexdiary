/**
 * The other nex apps (the shared module verbinden, since 0.1.2, plan "Entwurf Apps verbinden"): My account ›
 * Connections, place 3, a card per partner nexdiary uses (nextime, nextasks, nexfolk; V20: only these, the module knows
 * them by `in_use`), Server › Connections the operator's card "Andere nex-Apps" (E67: before "Schnittstellen"), and the pages
 * of the consent (`/connect/app`) and of the way back (`/connect/return`), which bring their own frame (since 0.1.8,
 * nexdiary puts only its sign-in around them). The marks of the partners come from the module.
 * Every request goes through nexdiary's client (its tab header, its errors with their codes).
 */
import { useTranslation } from 'react-i18next'

import { api } from '../../api/client'
import { useAuth } from '../../state/auth'
import { ConnectionsArea, ConnectionsOperatorCard, ConsentPage, ReturnPage, type VerbindenRequest } from '../../vendor/nexverbinden'

// eslint-disable-next-line react-refresh/only-export-components
export const verbindenRequest: VerbindenRequest = (path, init) => api(path, { method: init?.method, body: init?.body })


/** My account › Connections, place 3: the cards of the partners nexdiary uses. Only the operator gets "Einrichten" and
 * "Von Hand verbinden" for a new connection (verbinden 0.1.8, V42, V46). */
export function OtherApps() {
  const { i18n } = useTranslation()
  const { me } = useAuth()
  return <ConnectionsArea app="nexdiary" request={verbindenRequest} language={i18n.language} operator={me?.role === 'operator'} />
}

/** Server › Connections, first (E67): the switch and the addresses of the other nex apps. */
export function OtherAppsOperator() {
  const { i18n } = useTranslation()
  return <ConnectionsOperatorCard app="nexdiary" request={verbindenRequest} language={i18n.language} />
}

/** `/connect/app`: another nex app asks to connect (nexdiary grants nothing, but the way back of a start from the
 * other side comes here too). */
export function ConnectRoute() {
  const { i18n } = useTranslation()
  return <ConsentPage app="nexdiary" request={verbindenRequest} language={i18n.language} />
}

/** `/connect/return`: back from the other app, the connection is made. */
export function ReturnRoute() {
  const { i18n } = useTranslation()
  return <ReturnPage app="nexdiary" request={verbindenRequest} language={i18n.language} />
}
