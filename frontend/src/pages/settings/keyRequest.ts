/** nexdiary's client for the cards of the modules schluessel and mcp (its tab header, its errors with their codes). */
import { api } from '../../api/client'
import type { McpRequest } from '../../vendor/nexmcp'
import type { KeyRequest } from '../../vendor/nexschluessel/schluessel'

export const keyRequest: KeyRequest = <T,>(path: string, init: Parameters<KeyRequest>[1] = {}) =>
  api<T>(path, { method: init.method, query: init.query, body: init.body })

export const mcpRequest: McpRequest = (path, init) => keyRequest(path, init)
