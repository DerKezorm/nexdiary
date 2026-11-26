/**
 * My account › Connections (plan "Einstellungen", Verbindungen), in the plan's order, each only where nexdiary has it:
 * "Auf diesem Gerät installieren" (place 2; nexdiary has no iPhone app to pair, place 1), the other nex apps nexdiary
 * uses (place 3, the shared module verbinden), then nexdiary's own Immich (place 4), "API-Schlüssel" (place 5) and "KI-Werkzeuge (MCP)"
 * (place 6, the shared module mcp).
 */
import { ImmichCard } from './ImmichCards'
import { InstallCard } from './InstallCard'
import { ConnectionKeys } from './KeysCards'
import { ConnectionTools } from './McpCards'
import { OtherApps } from './VerbindenParts'

export function ConnectionsArea() {
  return (
    <>
      <InstallCard />
      <OtherApps />
      <ImmichCard />
      <ConnectionKeys />
      <ConnectionTools />
    </>
  )
}
