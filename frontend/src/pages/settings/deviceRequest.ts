/**
 * The iPhone and iPad app in the browser (the shared module geraete): the cards of `vendor/nexgeraete` call the
 * module's browser routes under `/api` (`routers/geraete.py`) through nexdiary's client (its tab header, its errors
 * with their codes); a refusal carries its code and, where the module sends one, `max`.
 */
import { api, ApiError } from '../../api/client'
import type { DeviceRequest } from '../../vendor/nexgeraete'

/** Where nexdiary mounts the module's browser routes. */
export const DEVICES_BASE = '/api'

/** My account › Connections, where the devices are paired. */
export const CONNECTIONS = '/settings/connections'

/** Server › Connections, where the operator allows the app and new devices (G30). */
export const SERVER_CONNECTIONS = '/settings/server-connections'

export const deviceRequest: DeviceRequest = async <T,>(path: string, init: Parameters<DeviceRequest>[1] = {}) => {
  try {
    return await api<T>(path, { method: init.method, query: init.query, body: init.body })
  } catch (error) {
    if (error instanceof ApiError) throw Object.assign(error, { max: error.values.max })
    throw error
  }
}
