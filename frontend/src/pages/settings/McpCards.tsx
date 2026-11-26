/**
 * nexdiary's AI tools (the shared module mcp, plan "MCP-Modul"), built only from the modules' parts:
 *
 * - My account › Connections, place 6: "KI-Werkzeuge (MCP)" (`ToolsCard` of schluessel) with "Rechte je Werkzeug" per
 *   key or program (`ToolRights`), the requests that wait (`PendingRequests`) and nexdiary's sentence on what a program
 *   gets to see (plan, section nexdiary);
 * - Server › General, "Schnittstellen" after "MCP-Zugang": programs, highest level, blocked tools
 *   (`McpOperatorSettings`);
 * - the page "Programm verbinden" at `/oauth/authorize` (`ConsentPage`) and the page of one request at
 *   `/mcp/requests/<id>` (`RequestPage`). nexdiary has no bell: a request waits in the card and on its page.
 *
 * Every request goes through nexdiary's client (its tab header, its errors with their codes).
 */
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { ToolsCard } from '../../vendor/nexschluessel'
import { ConsentPage, McpOperatorSettings, PendingRequests, RequestPage, ToolRights, type McpWords } from '../../vendor/nexmcp'
import { Notice } from '../../vendor/nexui'
import { keyRequest, mcpRequest } from './keyRequest'

const TOOLS = ['diary_overview', 'list_days', 'read_day', 'search_entries', 'list_values', 'add_note'] as const

/** nexdiary's words for its tools, levels and the extra "Einträge lesen". */
// eslint-disable-next-line react-refresh/only-export-components
export function useMcpWords(): McpWords {
  const { t } = useTranslation()
  return {
    tools: Object.fromEntries(TOOLS.map((tool) => [tool, t(`mcp.tools.${tool}`)])),
    levelHints: { read: t('mcp.levelHints.read'), write: t('mcp.levelHints.write') },
    extras: { entries: t('mcp.extras.entries') },
    extraHints: { entries: t('mcp.extraHints.entries') },
  }
}

const when = (iso: string, language: string) => new Date(iso).toLocaleString(language, { dateStyle: 'medium', timeStyle: 'short' })

/** My account › Connections, place 6: "KI-Werkzeuge (MCP)". */
export function ConnectionTools() {
  const { t, i18n } = useTranslation()
  const words = useMcpWords()
  return (
    <ToolsCard
      request={keyRequest}
      words={{ rightHints: words.levelHints, options: words.extras, optionHints: words.extraHints }}
      language={i18n.language}
      when={when}
      extra={(key) => <ToolRights request={mcpRequest} keyId={key.id} words={words} language={i18n.language} />}
    >
      <Notice tone="warn" testId="mcp-sees">
        {t('mcp.sees')}
      </Notice>
      <PendingRequests request={mcpRequest} words={words} language={i18n.language} when={when} viewHref={(entry) => `/mcp/requests/${entry.id}`} />
    </ToolsCard>
  )
}

/** Server › General, "Schnittstellen" after the switch "MCP-Zugang". */
export function McpOperator() {
  const { i18n } = useTranslation()
  return <McpOperatorSettings request={mcpRequest} words={useMcpWords()} language={i18n.language} />
}

/** `/oauth/authorize`: a program asks to work as the signed-in account. */
export function ConsentRoute() {
  const { i18n } = useTranslation()
  return <ConsentPage request={mcpRequest} words={useMcpWords()} language={i18n.language} />
}

/** `/mcp/requests/<id>`: one request with everything it would do, to allow or decline. */
export function RequestRoute() {
  const { i18n } = useTranslation()
  const { id = '' } = useParams()
  return (
    <div className="page">
      <RequestPage request={mcpRequest} id={id} words={useMcpWords()} language={i18n.language} when={when} />
    </div>
  )
}
