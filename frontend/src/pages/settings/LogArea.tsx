/**
 * Server › Log: the card "Log" of the shared module log (`vendor/nexlog`, bauplaene/log 1.0.0), built from the ui kit.
 * nexdiary hands it its client and its word for what it keeps.
 */
import { api } from '../../api/client'
import { LogCard as SharedLogCard } from '../../vendor/nexlog/LogCard'
import type { LogRequest } from '../../vendor/nexlog/log'

const request: LogRequest = <T,>(path: string, init: Parameters<LogRequest>[1] = {}) => api<T>(path, init)

export function LogCard({ things, thingsDative }: { things: string; thingsDative: string }) {
  return <SharedLogCard request={request} base="/api/logs" things={things} thingsDative={thingsDative} />
}
