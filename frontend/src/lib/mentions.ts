/**
 * People in an entry (V33, 26.11.2026): where a person from nexfolk mentioned in the own page leads. The server
 * says it from the connection of the moment (`GET /api/elsewhere/links`: `https://folk.example.com/?k={id}`, or
 * `null` without a connection, when nexfolk ended it or connections are off); then the name stays text. Only for the
 * writer's own pages: the contact is in the writer's nexfolk.
 */
import { useEffect, useMemo, useState } from 'react'

import { api } from '../api/client'
import type { MentionLink } from '../components/Markdown'
import { MENTION_ID } from './markdown'

type Links = { nexfolk: string | null }

/** The address of one contact from the server's form; nothing for any other form or id. */
export function contactAddress(template: string | null | undefined, id: string): string | null {
  if (!template || !/^https?:\/\/[^\s]+$/.test(template) || !template.includes('{id}') || !MENTION_ID.test(id)) return null
  return template.replace('{id}', encodeURIComponent(id))
}

/** Where a mention in the own page leads, asked once per page; the name as text until the answer comes, and for
 * good when it is `null` or the server cannot be asked. */
export function useMentionLink(): MentionLink {
  const [template, setTemplate] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    api<Links>('/api/elsewhere/links').then(
      (answer) => alive && setTemplate(answer.nexfolk),
      () => undefined,
    )
    return () => {
      alive = false
    }
  }, [])
  return useMemo(() => (id: string) => contactAddress(template, id), [template])
}
