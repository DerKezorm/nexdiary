/**
 * My account › Connections (plan "Einstellungen", Verbindungen), in the plan's order, each only where nexdiary has it:
 * "Auf diesem Gerät installieren" (place 2; nexdiary has no iPhone app to pair, place 1, and no connection to another
 * nex app, place 3), then nexdiary's own Immich (place 4), "API-Schlüssel" (place 5). No card "KI-Werkzeuge (MCP)":
 * nexdiary has no MCP access (E27).
 */
import { ImmichCard } from './ImmichCards'
import { InstallCard } from './InstallCard'
import { ConnectionKeys } from './KeysCards'

export function ConnectionsArea() {
  return (
    <>
      <InstallCard />
      <ImmichCard />
      <ConnectionKeys />
    </>
  )
}
