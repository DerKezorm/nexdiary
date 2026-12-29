# Anbindung der gemeinsamen Konto-Module an nexdiary

Stand 25.11.2026, Zweig `konten` (ab `v0.12.0`, Schema 18). **Gebaut, Stand in Abschnitt 0;** darunter der Plan. Zielstand der Module (aus
`bauplaene`, Zweig `konten`): **konten 0.3.9, oidc 1.1.0, post 0.1.1, ui 0.1.1**. Maßgeblich sind der Entwurf in nexlore
(`Development/nexapps/Baupläne/Entwurf Konten, Einrichtung und Anmeldung.md`, Tabellen „Entscheidungen“, „Teil 2“,
„Beim Bauen entschieden“), `bauplaene/konten/SCHNITTSTELLE.md` und `README.md` („Was ist neu“ bis 0.3.9),
`bauplaene/ui/README.md`, `bauplaene/post/SCHNITTSTELLE.md`. Vorlage ist nexnotes (`nexapps/nexnotes`, `main`, 1.1.0):
`backend/app/services/konten_store.py`, `konten_wanderung.py`, `kontenpost.py`, `post_store.py`,
`backend/tests/nexkonten_adapter.py`, `frontend/src/pages/settings/*`, `pages/AuthPages.tsx`. Im Zweifel die Lösung
von nexnotes nehmen.

Die Fassung vom 24.11. war gegen konten 0.2.x geschrieben; was sich seitdem geändert hat, steht in Abschnitt 13. Alle
Stellen im Code sind am 25.11.2026 auf diesem Zweig nachgesehen.

**Kurz:** Ein Umbenennen bricht in nexdiary nichts; alles hängt an `users.id`, auch die Verschlüsselung. Ein neues
Passwort kostet keine Seite (Datenschlüssel mit dem Hauptschlüssel verpackt, nie mit dem Passwort). nexdiary bringt
Teil 2 schon fast vollständig mit (zweiter Faktor mit Pflicht, Passkeys, Sitzungsliste, „Angemeldet bleiben“,
bekannter Browser, Bilder, Mail bei neuer Anmeldung); der Umbau ersetzt die eigenen Dienste durch die des Moduls und
hält dabei die Namen, an denen der Test „Bestand“ hängt. Neu für nexdiary: E-Mail mit Bestätigungslink, Anmelden mit
E-Mail, Benutzername änderbar (selbst und Betreiber), Passwort vergessen nach Regel 3, Mails über `post` in der Sprache
des Kontos, Kontenliste aus dem Modul.

## 0. Stand (26.11.2026)

### Zweiter Anbieter ohne Passwort (29.12.2026)

Module oidc 1.4.0 und ui 1.8.1. `routers/oidc.py` nimmt `linking.start`, `linking.finish` und `linking.overview`: Ob ein
Passwort nötig ist, entscheidet das Konto (`deps.has_password`), nie die Anfrage; beide Schritte der Rückkehr verlangen
eine volle Sitzung (`_full_session`, dieselbe Regel wie `require_account`). Der Kasten unter „Sicherheit“ ist
`MyProviders` des Moduls. `GET /api/oidc/{slug}/start?fresh=1` bittet den Anbieter um eine neue Anmeldung
(`prompt=login`); dorthin führt der Knopf unter `sign_in_again` im Profil (`SignInAgain.tsx`), die Absage nennt die
verknüpften Anbieter (`providers`).

### konten 1.4.0: Abschnitt Sicherheit aus dem Modul (05.12.2026, Zweig `konten-1.4.0`)

`konten` 1.4.0 und `ui` 1.7.0 (1.4.0 braucht `cancel` aus den Wörtern des Bausatzes, ab ui 1.6.0) per `sync.py copy`.
`pages/settings/SecurityCards.tsx` nimmt `SecondFactorBoxes`, `PasskeysBox`, `SessionsBox`, `RemainingAccess` und
`SecondFactorOffNotice` aus `vendor/nexkonten/SecurityBoxes`; die Aufrufe stehen als `securityCalls` in
`api/client.ts` (Sitzungen in den Feldern des Moduls: `device` ist dort ein gekoppeltes Gerät, nicht der Browsername).
App-eigen bleiben: Passwort, „Mail bei neuer Anmeldung“, Anbieter, der eingeschränkte Modus während der
Pflicht-Einrichtung, die Erfolgsmeldungen, der eigene Hinweis zum Link des Betreibers (`password_reset_notice`);
„Diese Geräte haben noch Zugriff“ nennt die Art je Eintrag. `lib/webauthn.ts` ist nur noch `passkeysAvailable` und
`answerWithPasskey` über `getPasskey`.

Nachgezogen auf den Stand des Moduls (09be939, 722cad5), Codes eines ersten Passkeys stehen für jedes Konto im Teil
„Wiederherstellungscodes“; `passkeyFinish` reicht das Passwort mit;
je Sitzung wieder Handy-Symbol (`phone`) und Netz (`address` = `network`, nie die Adresse selbst); die Rückfrage vor
„Überall sonst abmelden“ und das Kopieren über http kommen aus dem Modul. `RemainingAccess` ohne `byOperator`: bei
leerer Liste bleibt der Kasten weg, den Link des Betreibers sagt der eigene Hinweis (eigener Schalter, eigenes
„Erledigt“). Weggefallen bleiben: der Ersatz `authApi.methods()` für `passkeys_can_add`, das Ausblenden des Kastens
„Passkeys“ ohne https, die Zeile „Netz · zuletzt …“ (jetzt „Zeit · Netz“, für diesen Browser nur das Netz).

In allen Apps gleich (Besitzer der Apps, 05.12.2026, Modul 785f015): Konten ohne Passwort richten **keine**
Authenticator-App mehr ein (`totp/begin` und `totp/confirm` antworten `oidc_account`, 409), eine App von früher
schalten sie mit frischer Anmeldung beim Anbieter aus; die Schalter `totpWithoutPassword`/`codesWithoutApp` gibt es
nicht mehr. Neue Codes gehen mit jedem zweiten Faktor (`factor.new_codes`), der erste Passkey bringt Codes mit, `me`
nennt `passkeys`. Nach dem Passwort antwortet die Anmeldung `code: false` nur noch, wenn der Passkey der zweite
Schritt ist **und** keine Codes übrig sind; sonst nimmt das Codefeld einen Wiederherstellungscode. Die Codes beim
letzten Passkey leert das Modul (`passkeys.remove`), nicht mehr `routers/passkeys.py`.

### Durchgang „Module“ (26.11.2026, Zweig `einst-module`)

Aus `bauplaene-module` (`einst-module`, zuletzt 84d152a), je `tools/sync.py copy`, `check` grün. Nach den Entwürfen in
nexlore (Update-Prüfung U1 bis U21, MCP-Modul samt Entscheidungen 1 bis 16, KI-Anbieter K1 bis K18) und
`AUFTRAG-MODULE.md`, `AUFTRAG-RUNDE2.md`. Fragen und Modulfehler in `einst-fragen/nexdiary-module.md`.

| Modul | Fassung | was nexdiary dafür gebaut hat | alte Wege als Hüllen | Umwege (`TODO`) |
|---|---|---|---|---|
| sicherung | 1.0.5 (mit ui 1.1.3, schluessel 1.1.2) | nichts Eigenes; kein App-Test suchte den alten Wortlaut oder klickte „Jetzt sichern“ | `/api/backups/*` wie bisher | – |
| updates | 0.1.2 | `services/updates.py` = Konfiguration des Moduls (Schalter `update_check` wie bisher, ungespeichert an; keine Glocke, also kein Blick im Hintergrund, U19), `routers/about.py` = Wege des Moduls mit den Namen von 0.12.0, Kästchen „Nach neuen Versionen sehen“ auf der Einrichtungsseite (`SetupIn.update_check`, `at_setup`), Über-Seite über `useUpdates` (Mitglieder ohne Karte, U15), Satz „was hinausgeht“ nennt Push und „Automatisch ausformulieren“; seit 0.1.2 Adapter `has_bell = False` (der Vertrag prüft: kein Blick im Hintergrund, der erste Besuch eines Betreibers auf „Über“ fragt einmal) und `UpdateSetupRow bell={false}` (Satz „Wenn du Einstellungen › Über nexdiary öffnest …“) | `/api/about…` dieselben Wege; Mitglieder bekommen die alte Form leer mit `hidden` (U21) | – |
| mcp | 1.1.4 (neu) | Tabellen `mcp_keys`, `mcp_clients`, `mcp_codes`, `mcp_spent`, `mcp_tool_rights`, `mcp_requests` als Zusatz (`db.ADDITIONS`, 0.12.0 startet weiter); Art `mcp` (`nxdm_`, Stufen read/write, Extra `entries` „Einträge lesen“), Programme über OAuth (`/api/oauth/…`, Zustimmung `/oauth/authorize`), Werkzeuge `diary_overview`, `list_days`, `read_day`, `search_entries` (10 je Minute), `list_values`, `add_note` (`services/mcp_tools.py`); Namen der Schlüssel, Angaben und Antworten der Rückfragen mit dem Datenschlüssel der Person versiegelt; MCP ab Werk aus (404); „KI erlaubt“ ruht Schlüssel und Programme (über `nexki.chain.for_programs`); Rückfragen melden sich per Push (MCP 14; `routers/mcp.notify`, der Adapter hört mit, `notified()`); seit 1.1.1 läuft eine Rückfrage nur mit unveränderten Argumenten (Adapter `change_arguments` öffnet und versiegelt den Körper neu); Karten: „KI-Werkzeuge (MCP)“ mit Rechten je Werkzeug und wartenden Rückfragen, `McpOperatorSettings` unter „Schnittstellen“, Seiten `/oauth/authorize` und `/mcp/requests/<id>`; Programmwege ohne Tab-Kopf (`middleware.PROGRAM_PATHS`) | `/api/api-tokens` und `/api/admin/api-tokens` zeigen und berühren nur API-Schlüssel wie bisher | – (seit 1.1.2: `foreign_call` sagt `None`, `foreign_text` ist der Tag einer Notiz nur des anderen Kontos, den nur dessen `diary_overview` nennt) |
| ki | 0.1.2 (neu) | `services/ki_store.py` über die Einstellungen von vorher (`ai_provider` …, neu `ai_enabled`, `ai_mode`, Grenzen), eigene Zugänge in `ai_own_access`, „Was ging hinaus“ in `ai_events` (Text mit dem Datenschlüssel der Person versiegelt); `services/ai.py` fragt über `nexki.ask` (Aufgaben `formulate_*`, `auto_*`, `followups`, `summary_*`; 6 je Minute, 60 je Tag), Material zwischen Marken, `settings.adopt` beim Start; Wege `/api/server/ai`, `/api/me/ai`; Bereiche Server › KI-Anbieter (Modulkarten plus „Automatisch ausformulieren“) und Mein Konto › KI (Modulkarten plus „Was hinausgeht“ und das Ausformulieren am Morgen); seit 0.1.1 nennt der Adapter die alten Kennungen (`old_codes`), das `ModelsIn` des Moduls heißt `AiModelsIn` (`schema_names`), seine Modelllisten stehen wieder in der Beschreibung | `/api/ai…`, `/api/settings/ai…` mit Form und Kennungen von 0.12.0 (`ai_off` 403, `ai_daily_limit` 429), `operator_view` dazu `enabled` | – |
| verbinden | 0.1.14 (neu) | Tabellen `vb_*` als Zusatz (`models_verbinden.py`), `services/verbinden_store.py` (`in_use`: nextime, nextasks, nexfolk; Vorsilben `nxdv_`, `nxdvr_`, `nxdvc_`; nexdiary gewährt nichts), `routers/verbinden.py`, Wege zwischen den Apps ohne Tab-Kopf (`middleware.PROGRAM_PATHS`), Widerrufe im Takt; Karten unter Mein Konto › Verbindungen (Platz 3), „Andere nex-Apps“ unter Server › Allgemein nach „Schnittstellen“ (V22), Seiten `/connect/app` und `/connect/return`; seit 0.1.4 `Store.set_local_allowed` (Haken „Verbindungen ins eigene Netz“, Einstellung `connect.local_network`) und `on_disconnected` (`routers/verbinden.disconnected`: nexdiary hat nach dem Trennen nichts Eigenes wegzuräumen, nur eine Logzeile). Gast (Runde 2 Teil B): `routers/elsewhere.py` und Karte „Aus deinen anderen Apps“ in der Schreibansicht unter „Deine Notizen“ (Ort bestätigt, V33): Termine des Tages aus nextime (`calendars.read`), erledigte Aufgaben aus nextasks (`tasks.read`; Wortlaut und Umfang noch Entwurf), Personen aus nexfolk (`people.read`, nur Kennung und Name). **V33:** ein Tippen auf eine Person setzt `[Name](nexfolk:<Kennung>)` an die Schreibmarke (Editor-Knoten `editor/mention.ts`, ohne Schreibmarke ans Ende) und den Namen als Tag; gezeigt auf der eigenen Seite (`EntryPage`) führt er zum Kontakt `<Adresse>/?k=<Kennung>` aus `GET /api/elsewhere/links` (Adresse der Verbindung; `null` ohne Verbindung, bei `refused`/`off` oder ausgeschalteten Verbindungen: dann Name als Text). Die Erwähnung ist Inhalt des Eintrags und mit ihm versiegelt; Auszug, Wörter, Suche, Buch, KI, MCP und geteilte Tage bekommen nur den Namen (`diary.plain_mentions`). Seit 0.1.8: `Store.account_card` (Anzeigename, Benutzername, Profilbild unter `/api/avatars/<id>?v=<Stand>` wie `avatarUrl`, keine Farbe der Person), `account_name` ist jetzt der Benutzername; `ConnectionsArea operator` aus `me.role`; `/connect/app` und `/connect/return` nur im Anmeldewächter, den Rahmen bringt das Modul (`PAGE_FRAME`); kein eigener Schalter fürs eigene Netz | – (nexdiary hatte keine Verbindung) | – Seit 0.1.12 bis 0.1.14 (`dd07746`, `e12760e`, `caafd08`): Beispieladressen der Modultests in `172.16.0.0/12`; Zwecke über eine Person (`*.about`) für nexfolk, die diese App weder gewährt noch nutzt (der Vertragsfall `test_nexverbinden_about.py` überspringt sich hier). |

**Ausnahmen in den Vertragstests:** keine mehr bei ki (seit 0.1.1 nimmt der Vertrag nexdiarys alte Antworten an
`POST /api/ai/formulate`); bei mcp läuft seit 1.1.2 auch der Fall „fremde Daten“ (Frage 3 und 12 erledigt). Nachzug auf 9bc9f73
(`NACHZUG-9bc9f73.md`): mcp 1.1.1, updates 0.1.2, ki 0.1.1, verbinden 0.1.3; auf 80a3dd0 (`NACHZUG-80a3dd0.md`):
mcp 1.1.2, schluessel 1.1.1, verbinden 0.1.4, die vitest-Vorlagen `nexmcp`, `nexschluessel`, `nexverbinden` neu mit
nexdiarys Werten; kein App-Test suchte die alte Knopfreihenfolge, „Speichern“ in den Rechten oder `areasAll`. Auf 7fb9279
(`NACHZUG-7fb9279.md`): ui 1.1.2 (E65 `formatDay`, `formatMoment`), schluessel 1.1.2, mcp 1.1.3, verbinden 0.1.5,
sicherung 1.0.5, ki 0.1.2 (der Vertrag liest alte Antworten auch als Text, Werte aus „Was ging hinaus“; nexdiary
antwortet weiter mit `detail` als Objekt, keine Ausnahme nötig, keine übersprungenen ki-Fälle). Eigene Datumsformen der
Einstellungen auf den Helfer: Schlüssel, Verbindungen, KI-Werkzeuge nehmen die Vorgabe der Module (kein eigenes `when`
mehr), „Was ging hinaus“, Passkeys („angelegt 26.11.2026 · zuletzt heute, 14:05“), angemeldete Geräte, Kontenliste,
Hauptschlüssel („Zuletzt gesichert: heute, 14:05.“) über `formatDay`/`formatMoment`; die Sicherungen in der Zone der
Person über `lib/when.momentInZone` (dieselbe Form, Uhr des Kontos). Auf 84d152a (`NACHZUG-84d152a.md`): ui 1.1.3 (Server ›
Allgemein mit `parts` `limits`, `features`, `interfaces`, `nexApps`, `webPush`, `languages`, Test in
`pages/Structure.test.tsx`), verbinden 0.1.6, mcp 1.1.4 (Vorlagen neu mit nexdiarys Werten). Danach verbinden 0.1.8 aus `bauplaene-konten` (d2e8102)
auf `main`, Vorlage `nexverbinden.test.tsx` neu mit nexdiarys Paar; dann 0.1.11 (a2d6cac: Karte „Andere nex-Apps“ ohne Hülle; 22671dd: Zustimmungsseite fragt einmal,
„Andere nex-Apps“ rollt bei `#nex-apps` ins Bild), Vorlage erneut. MCP 14: eine wartende Rückfrage
kommt per Web Push (`notices.mcp_waiting`). MCP 15: nexdiary hat keinen Verlauf von Einträgen, nichts gebaut.

### Durchgang „Einstellungen“ (26.11.2026, Zweig `einst-desktop`)

Nach dem Bauplan in nexlore `Development/nexapps/Baupläne/Bauplan Einstellungen.md` (E1 bis E29, dazu E31, E33,
E34). Aus `bauplaene-stand` (Stand `bef0132`): **`ui` 1.1.0, `konten` 1.1.0, `oidc` 1.2.0, `post` 1.1.0, `log` 1.0.0,
`sicherung` 1.0.1, `schluessel` 1.0.0**, je `tools/sync.py copy`, `check` grün; jede Vorlage im Frontend trägt in der
ersten Zeile `// Vorlage <Paket> <Fassung>`. ruff nimmt `app/vendor` und die Vertragstests der Module aus
(`pyproject.toml`). App-Version unverändert 0.12.0, kein Release.

| Bereich | woher jetzt | was gewandert ist (alt → neu) |
|---|---|---|
| Gerüst | `SettingsLayout`, `SettingsNav`, `SettingsPage` (ui) in `pages/SettingsPage.tsx`, Bereiche in `pages/settings/areas.ts`, Inhalt je Bereich in `SettingsAreas.tsx` | `/einstellungen/…` → `/settings/<slug>` (englische Slugs); jede alte Adresse leitet dauerhaft weiter (`FORMER_SLUGS`, `/einstellungen/erinnerungen` → `/settings/notifications`, `/konto` und `/ueber` wie bisher); auf dem Handy Liste unter `/settings`, Bereich mit Rückweg; eigene `SettingsNav.tsx` weg |
| Profil | `PAGES.profile` (konten), `UnconfirmedEmailBox` (Route `POST /api/me/email/prove`), `SignOutCard` | ohne Untertitel; Abmelden als Modulkarte |
| Sicherheit | `SecurityCards.tsx` auf dem Bausatz | Fenster (Passwort ändern, Codes, Faktor aus) über `ConfirmDialog` des Bausatzes (E31) |
| Darstellung | `AppearanceArea.tsx`: „Aussehen“ (`AppearanceCard` des Moduls) zuerst mit den Paletten, „Auf dem Handy“, „Aufbau ‚Heute‘“, „Aufbau des Tagebuchs“ | Hell/Dunkel am Konto (`accounts.theme` aus `profile.mode`, `PUT /api/me/theme`); „Meine Werte“ als Haken (`CheckboxRow`) |
| Schreiben, KI | `AccountPage.tsx` (`writing`, `ai`), `ValuesCard`, `PromptsCard`, `TemplatesCard` | eigene Bausteine → Bausatz |
| Benachrichtigungen | `NotificationsArea.tsx`: `NotifyWays` (Mailadresse, dieser Browser mit Probe, alle Browser mit Umbenennen und Entfernen), dann „Wann erinnern“ (`PushCards.tsx`) | Bereich „Erinnerungen“ → „Benachrichtigungen“ (alter Slug leitet weiter); Push-Geräte von früher stehen hier; Probe `POST /api/push/test`, Entfernen nur eigener Browser `DELETE /api/push/devices/{id}` (E34, beides gab es schon) |
| Verbindungen | `ConnectionsArea.tsx`: „Auf diesem Gerät installieren“ (`InstallCard.tsx`, `lib/install.ts`), `ApiKeysCard` (schluessel, `KeysCards.tsx`), Immich (app-eigen, `ImmichCards.tsx`) | `components/ApiTokens.tsx` weg |
| Allgemein | „Grenzen“ mit „Speicher für neue Konten“ (E44: Vorgabe neuer Konten in GB, leer ohne Grenze, eigenes Speichern; Einstellung `new_account_storage_gb`, ungespeichert der Wert von „GB je Person“) und „Funktionen“ (`AttachmentsCard.tsx`), „Web Push“ (`PushServerCard`, E13: eine Karte statt eines Bereichs), „Sprachen“ | Bereich „Web Push“ → Karte; Schalter „API-Tokens“ → „Schnittstellen“ |
| Verbindungen (Server) | `server-connections` (E67, ui 1.2.1): „Andere nex-Apps“ (`ConnectionsOperatorCard`, verbinden, `VerbindenParts.tsx`), dann „Schnittstellen“ (`InterfacesCard`, schluessel, `KeysCards.tsx`, mit den MCP-Einstellungen nach „MCP-Zugang“) | beide Karten standen unter Allgemein; `/settings/general#nex-apps` und `#interfaces` leiten mit dem Anker hierher |
| Anmeldung | `SignInPage` (konten) + `SignInProviders` (oidc) in `SignInArea.tsx`; „Bereit fürs Internet?“ aus dem Modul | `SignInCards.tsx` weg; `GET/PUT /api/server/sign-in` (`signin.view`/`change`, Faktor aus nur mit Passwort), `GET /api/server/readiness` (`readiness.module_check`) mit nexdiarys Punkten „Einträge verschlüsselt“ (nach der Bremse) und „Hauptschlüssel gesichert“ (am Ende) |
| Mail | `MailCard` (post) über `/api/server/mail` (`routers/mail.py`) | eigene SMTP-Schicht und seit E51 auch die Hülle `services/mailer.py` weg: `kontenpost.configured`, `deliver` (`outbox.deliver_now`), `send_test`, `MailError` mit den alten Kennungen; der Test „Bestand“ fängt die Mail im Block `AFTER_THE_CHANGE` über `nexpost.testing.catch_mail`; „Anmeldeweg gelöst“ ist ein Brief des Moduls in der Sprache des Kontos über die Outbox (E26); Outbox mit `key` und eindeutigem Index |
| Speicher und Sicherung | Modul sicherung (`StorageArea`, `/api/server/storage`), Haken `services/backup_hooks.py`, dann nexdiarys „Verschlüsselung“ mit „Hauptschlüssel sichern“ (`ReadinessCards.tsx`) | Archivformat unverändert (Hauptschlüssel nie in der Sicherung); neu Uhrzeit (`backup_time`, 03:00) und „Jeden Monat“; alte Wege `/api/backups/*` mit `x-nexdiary-password` über `legacy_router` in alter Form; `archives.tidy_at_start()` beim Start |
| KI-Anbieter, Immich (Server) | `AiCard.tsx`, `ImmichServerCard` | app-eigen, auf dem Bausatz |
| Konten | `AccountsTab.tsx` mit `capsOf`, Speichergrenze je Konto (`PUT /api/accounts/{id}/storage-limit`), Rechte „KI erlaubt“, „Immich erlaubt“, Löschen mit 30 Tagen und Zurückholen (`POST /api/accounts/{id}/restore`), `WhatYouSee`, `AllKeysCard` (schluessel) | Karte „Speicher je Person“ weg: `storage_per_person_gb` wird beim ersten Start die Grenze jedes Kontos und die Vorgabe neuer Konten (E24, `quota.default_limit`); der alte Weg `PUT /api/settings` setzt weiter alle (Frage 5); mehrere Betreiber, nie der letzte; endgültiges Löschen stündlich (`manage.purge_due`) |
| Log | Modul log: `services/logs.py` = `configure` + `from ..vendor.nexlog import *`, `routers/logs.py` = `nexlog.api.router`, `LogCard` | Datei, Stufen und Wege unverändert; geschwärzt `nxa_` |
| Über | `AboutPage` (ui) in `pages/AboutPage.tsx` | eigene Seite → Bausatz |

**Server, konten 1.1.0:** `Account.deleted_at`, `Account.storage_limit` über `db.ADDITIONS` (ohne neue Schemanummer,
0.12.0 startet weiter); beim Anlegen von `deleted_at` genau einmal `email_proven = 1` für jede zählende Adresse (E23).
`Account.out` und `Account.in_use()` ersetzen jede Abfrage auf `blocked_at`: ein gelöschtes Konto meldet sich nicht an,
fehlt in Teilen, Familie und Zeitkapseln und bekommt keine Post (`post_store.recipient`, `kontenpost.send_now`,
`notices`); Freigaben und Kapselschlüssel bleiben für das Zurückholen und gehen mit dem endgültigen Löschen.
`KontenStore` beantwortet `ManageStore`, `ThemeStore`, `SignInStore`; `shut_out` beendet Sitzungen, wartende
Anmeldungen und Links.

**Server, schluessel 1.0.0:** `services/schluessel_store.py` (`CONFIG`: `nxa_`, nur lesen, 20 je Konto, nie ab Werk,
Schalter `api_tokens_allowed`, `api_off` 401), Namen weiter mit dem Schlüssel des Kontos versiegelt (die Übersicht des
Betreibers nennt nur das Konto), `keys_wait` = `totp.factor_missing`. Neue Wege `/api/connections/…`; die alten
`/api/api-tokens` und `/api/admin/api-tokens` rufen `keys.*` und antworten in alter Form (E33). Ein Konto, das den
verlangten zweiten Faktor schuldet, erreicht in voller Sitzung seine Schlüsselwege (`deps.KEY_PATHS`), die Schlüssel
ruhen bis zum Faktor; vor dem zweiten Schritt und bei den Codes bleibt alles gesperrt. Die Prüfung beim Vorlegen bleibt
nexdiarys (`apitokens.authenticate`, Bremse je Schlüssel).

**Umwege** (Fragen in `einst-fragen/nexdiary.md`): keine mehr. Die Hülle `mailer.py` ist mit E51 weg (Frage 3:
der Test „Bestand“ fängt die Mail im Block `AFTER_THE_CHANGE` am Mail-Modul). Die Umwege bei sicherung (Fragen 1, 2, 14) und der Name in `nexschluessel.test.tsx` (Frage 7)
sind mit 7685875 und b0d3618 weg. Fenster, die die App auch außerhalb der Einstellungen nutzt, bleiben vorerst (E33,
„Nach Stufe 1“).

**Tests neu:** `backend/tests/test_einstellungen.py` (Löschen mit 30 Tagen und Zurückholen, Grenze je Konto und alter
Weg, Rechte, mehrere Betreiber, Anmeldekarte, Faktor aus nur mit Passwort, Bereitschaft mit nexdiarys Punkten, Theme,
Wanderung von 0.12.0, Brief „Anmeldeweg gelöst“, alte Schlüsselwege über das Modul, keine Post an Gelöschte; je eine
Mutation rot), `frontend/src/pages/Structure.test.tsx` (Bereiche, Reihenfolge der Karten, jede alte Adresse; Mutation
rot); Adapter `nexlog_adapter.py`, `nexsicherung_adapter.py`, `nexschluessel_adapter.py` neu, `nexkonten_adapter.py`
um `age_deletion`, `provider_active`, `readiness`, `nexpost_adapter.py` um `account`, `client`. Angepasst ohne
Abschwächen: `test_totp.py`, `test_hardening_auth.py` (Schlüsselwege beim geschuldeten Faktor, siehe oben).

**Nachgezogen auf `bauplaene-stand` 7685875** (E33 bis E38, Fassungen unverändert, `check` grün je Modul):
„Einträge“/„Einträgen“ als `things`/`thingsDative`; „Andere Hauptschlüssel“ als Wortlaut der App über `blockedText`
(der Satz vom Server und `routers/backups._viewer` sind weg); neueres Schema als `too_new` der App (alter Weg wieder
`too_new: true`); Zeiten der Sicherungskarten in der Zone der Person (`when`); `KontenStore.on_shut_out`/`on_back`:
kein Push und keine Immich-Anfrage, solange ein Konto gesperrt oder gelöscht ist, die Browser bleiben angemeldet
(Adapter `push_ready`); der Betreiber sieht den Anfang eines Schlüssels nicht mehr (alter Weg: `prefix` leer). Zwei
kleine Fehler von sicherung (Frage 14) sind mit b0d3618 im Modul behoben, ihre Umwege wieder heraus.

**Nachgezogen auf a374e3c und Verweise (E39):** post, log, konten neu kopiert, `check` grün je Modul; die Vorlage
`nexkonten.cards.test.tsx` von Hand („Gespeichert.“ erst nach echtem Speichern). Kein App-Test erreichte einen echten
Mailserver; der log-Adapter prüft `Bearer nxa_…`. Alle Orte in Texten, Fehlern, Mails, Pushes, `reset_link`, README
und `docs/api.md` heißen wie die Navigation (Liste in `einst-fragen/nexdiary.md`, Frage 15), festgehalten von
`frontend/src/i18n/places.test.ts` und `test_mails_pushes_and_answers_name_the_places_of_today`. Der Anbieter schickt
nach dem Verknüpfen nach `/settings/security` (`oidc_store.ACCOUNT_PAGE`).

**Gemeinsame Runde (86a0cce, E45 bis E48):** alle sieben Module neu kopiert, `check` grün; neue Konten beginnen mit
„Wie das System“ (`profile.mode`); Orte als Gruppe › Bereich › Karte, auch im README (`places.test.ts` prüft die Form);
„angleichen“ der Galerie umgesetzt bis auf „Passkey hinzufügen“ ohne öffentliche Adresse (Grund und Frage in
`einst-fragen/nexdiary.md`, Frage 16).

**Eigene Sprachen aus dem Modul sprachen 1.0.0 (E51):** `services/locales.py` = `configure(AppConfig(app_name=
"nexdiary", folder=<NEXDIARY_LOCALES_DIR, sonst <daten>/locales>, built_in={"de", "en"}))` plus `from
..vendor.nexsprachen import *`; `routers/locales.py` = `nexsprachen.api.router(operator=require_operator,
error=<nexdiarys Form>)` unter `/api/locales` (Wege und Antworten von 0.12.0, die Liste nennt die eingebauten Sprachen
vorn mit `built_in`, `own`); Profilsprache und Sprache der Seite nehmen genau, was 0.12.0 nahm (eingebaut oder eine lesbare Datei, E52;
`nexsprachen.known` nur für die Auswahlliste). Seite: `LanguagesCard` des
Moduls (`pages/settings/LanguagesArea.tsx`, Vorlage aus nexdiarys englischen Texten, Anfragen über nexdiarys Fetch mit
`X-Nexdiary-Client`, ohne den der Server Änderungen mit `client_required` ablehnt), i18n über `ownLanguages`
(`i18n/index.ts`: `own`, `BUILT_IN`, `languageOptions`); die alte Karte und ihre Wörter sind weg. Vertragstests
`tests/nexsprachen` (Adapter `nexsprachen_adapter.py`), `test_locales.py` auf die Liste mit `own` umgestellt. Seit a335909 behalten die Wege in `/api/openapi.json` ihre Namen
von 0.12.0 (`operationId` wie `list_locales_api_locales_get`, die Zusammenfassungen, Schema `LocaleEntry`;
`routers/locales.OPERATION_IDS`, `SUMMARIES`, `SCHEMA_NAMES`). Die Beschreibung gibt nexdiary nur mit
`NEXDIARY_API_DOCS` aus; der Vertragstest liest sie über `description()` des Adapters (`app.openapi()`).

**konten 1.1.2 (A6):** „Neues Passwort“ im Fenster „Passwort ändern“ (`fieldLabel('change', …)`) und auf der Seite
eines Links (`fieldLabel('reset', …)`); Einrichtung und Einladung bleiben „Passwort“. Der neue Anmelde-Vertragstest
ist grün (nexdiary prüft auch bei unbekannten Namen ein Passwort).

**E59:** „Auf welchem Weg“ zeigt „Browser mit Mitteilungen“ immer (auch leer, „Noch kein Browser.“), je Browser `sm`
danger „Entfernen“ (`Push.test.tsx`, Mutation rot). sprachen 1.0.2: die angebotene Vorlage nimmt der eigene Server
zurück (`offered_template` im Adapter aus nexdiarys englischen Texten samt Modulwörtern, Vorlage mit `ENGLISH`).

**E57 (dcbd5d1):** sprachen 1.0.1 (Rückfrage „Sprache entfernen“ vor dem Entfernen), konten 1.1.1, schluessel 1.0.1
kopiert, die drei Vorlagen von Hand mit nexdiarys Werten übernommen; nexdiary braucht keine der neuen Stellen der
Karte API-Schlüssel (`offAction`, `made`).

**Knopfgrößen (Galerie-Endlauf):** `components/AccountButton.tsx` gibt die Größe aus `BUTTONS` weiter
(`buttonSize`); die kleinen Knöpfe des Moduls („Verwalten“, „Passkey entfernen“, Links erneut senden …) sind klein
(`AccountButton.test.tsx`, Mutation rot).

**Alte Namen in der API-Beschreibung (E53, 0e372f1):** `routers/backups.py` gibt `routes.FORMER_SCHEMAS` und
`routes.former_names("/api/backups")` mit (operationIds, summaries, Schemas der eigenen Sicherungswege von 0.12.0);
die Sprachwege seit a335909. `tests/test_openapi_names.py` hält jeden Weg und jedes Schema von `konten` fest
(`tests/openapi/konten-names.json`); verhaltensbedingt anders nur die summary von `DELETE /api/accounts/{id}`. Der
Vertragstest von sicherung, der nexdiarys eigenes `NoteIn` für eines des Moduls hielt, ist seit 130e4e9 grün (Frage 17).

**Passkeys aus dem Modul (1ce1a8f, E49):** `GET /api/auth/me` sagt `passkeys_can_add` (`passkeys.can_add` des Moduls seit
c0b07ab, auch hinter `services/passkeys.available` und `/api/auth/methods`), der Kasten „Passkeys“ zeigt `PasskeyAddition`; „Was ist neu“
zeigt in jedem Eintrag auf den heutigen Ort; der Satz unter Grenzen nennt „Server › Konten › Verwalten“.
**Läufe danach:** pytest **2099 bestanden, 4 übersprungen**; vitest **1132 bestanden** (95 Dateien); ruff, lint, build
sauber; Playwright `draft_on_leave.py` 5 von 5, `nexoidc_e2e.py` 9 von 9.

**Läufe (26.11.2026, nach 86a0cce):** ruff sauber; Backend `pytest` **2097 bestanden, 4 übersprungen** (Gründe wie
unten); Frontend `npm run lint` sauber, `vitest` **1121 bestanden** (95 Dateien), `npm run build` sauber; Playwright
kopflos `draft_on_leave.py` 5 von 5, `nexoidc_e2e.py` 9 von 9.

**Läufe (26.11.2026, nach a374e3c, E39 und E44):** ruff sauber; Backend `pytest` (mit `NEXDIARY_REQUIRE_FFMPEG=1`,
samt Vertragstests aller sieben Module) **2095 bestanden, 4 übersprungen** (Gründe wie unten); Frontend `npm run lint`
sauber, `vitest` **1117 bestanden** (95 Dateien), `npm run build` sauber; Playwright kopflos `draft_on_leave.py` 5 von
5, `nexoidc_e2e.py` 9 von 9.

**Läufe (26.11.2026, nach 7685875, `einst-werkzeug/reihe.sh nexdiary ende`):** ruff sauber; Backend `pytest` (mit
`NEXDIARY_REQUIRE_FFMPEG=1`, samt Vertragstests aller sieben Module) **2093 bestanden, 4 übersprungen** (2 Einladung mit
festem Benutzernamen, die nexdiary nie hatte; 1 Schlüssel je Bereich, die nexdiary nicht kennt; 1 eigener Scanner nur
auf den Entwicklungsrechnern); Frontend `npm run lint` sauber, `vitest` **1112 bestanden** (94 Dateien), `npm run
build` sauber. Playwright kopflos gegen den Bau: `draft_on_leave.py` alle 5 Prüfungen, `nexoidc_e2e.py` alle 9 (alte
Adresse `/einstellungen/anmeldung` führt nach `/settings/sign-in`, Knöpfe „Bearbeiten: <Name>“/„Entfernen: <Name>“ mit
`exact=True`).

### Konto-Module 1.0.0 (26.11.2026, Zweig `konten`)

Backend und Oberfläche laufen auf den eingefrorenen Modulen **konten 1.0.0, oidc 1.1.2, post 1.0.0 und dem Bausatz ui
1.0.0** (Zweig `konten`, kopiert aus `bauplaene` `3c55402`, `sync.py check` ok; vorher 0.3.9, direkt nachgezogen nach
„Für Adapter (gegenüber 0.3.9)“ und „Nachziehen auf 1.0.0“ in `konten/README.md`). Die Abschnitte 1 bis 15 unten sind die
Bestandsaufnahme und der Plan vor dem Umbau (sie stimmen), gebaut ist es wie in den Tabellen hier.

| Teil | Wo | Was |
|---|---|---|
| Store | `services/konten_store.py` | `KontenStore` über `users`, `invites`, `auth_sessions`, `passkeys`, `api_tokens`, `password_resets` und die neuen Tabellen; alte Fehlerkennungen über `OLD_CODES` (`invalid_account_name`, `name_taken`, `invalid_email`, `sign_in_again`, `totp_code_wrong`, `totp_enrolment_expired`, `second_factor_required`); Sperre nach **10** Fehlversuchen (`LOCK_AFTER`), 15 Minuten, auf der Uhr der App |
| Adresse | `users.email_confirmed` (zählt, Vorgabe 1: jede Adresse von 0.12.0 zählt), `users.email_proven` (Vorgabe 0), `users.email_source` (`provider` für Anbieteradressen von Konten ohne Passwort) | wartende Adresse in `email_changes` (Link `/email/<token>`), angebotene Anbieteradresse in `offered_email*`, „Nein, danke“ in `declined_email` |
| Wanderung | `db.ADDITIONS` (`_additions_accounts`), **ohne neue Schemanummer** (Schema bleibt 18) | nur ergänzend: Spalten mit Vorgabe an `users`, `invites`, `password_resets`, `auth_sessions.kind`; Tabellen `former_names`, `email_changes`, `setup_claims`, `failed_unknown`, `mail_outbox`; Sicherung davor beim ersten Mal; `device_key` je Konto; eindeutiger Index `lower(name)` erst nach dem Zählen, `lower(email)` nicht eindeutig. **0.12.0 startet weiter auf dem Ergebnis** (Rückweg, Test `test_konten.py`). Aufzeichnung: `tests/schema/v18.sql` neu, `tests/schema/released/0.12.0.sql` ist der Stand von 0.12.0 |
| Zweiter Faktor für alle | Einstellung `two_factor_required` | Vorgabe jetzt **aus**; eine Datenbank von 0.12.0 **mit Konten und ohne Zeile** bekommt beim ersten Start die Zeile `true` (sie hatte „an“ ab Werk); danach entscheidet der Betreiber |
| Post | `services/post_store.py`, `services/kontenpost.py`, `mailer.send_letter` | alle Mails über das Konto (Einladung, Links, Bestätigung, neuer Benutzername, Adresse geändert, Faktor zurückgesetzt, neue Anmeldung, Testmail) sind Briefe von `post` in der Sprache des Kontos (sonst des ersten Betreibers, sonst Englisch) mit Logo (`assets/mail-logo.png`), gehen **sofort** durch `mailer._send` (die eine Stelle, die SMTP spricht; Test „Bestand“); was der Server nicht nimmt, wartet im Postausgang (Arbeiter in der Minutenrunde). Ausnahme „Passwort vergessen“: sofort, und scheitert die Mail, fällt der Link weg. Erinnerungen und „Verknüpfung gelöst“ bleiben nexdiarys eigene Mails |
| Routen | `routers/auth.py` (Einrichtung, Anmelden, Profil, Adresse, Sitzungen, Zugänge, Betreiber), `invites.py`, `resets.py`, `totp.py`, `passkeys.py`, `oidc.py` (`/api/oidc/me/address`), `settings.py` | Feldnamen und Antworten von 0.12.0 bleiben (Antworten bekommen nur Felder dazu). Neu: `PUT /api/accounts/{id}/name`, `/display-name`, `DELETE /api/accounts/{id}/email`, `GET /api/accounts/{id}/remove-counts` (`{pages, photos}`), `GET /api/accounts/{id}/totp/reset`, `GET /api/auth/totp/setup`, `GET/POST /api/email/{token}`, `POST /api/me/email/resend`, `DELETE /api/me/email/pending`, `GET /api/auth/access`, `POST /api/auth/access/disconnect`, `/seen`, `PUT /api/me/new-sign-in-mail`, `POST /api/me/password-reset-notice/seen`; `/api/v1/me` mit `id`. Keine Route fällt weg (also kein 410) |
| Sitzungen | `security.py` (eigene Schicht wie bisher, Cookie `nexdiary_session`, Stufen `setup`/`codes`), Merkzeichen bekannter Browser aus dem Modul (`sessions.mark`/`known_mark`) im Cookie `nexdiary_device`; das Format von 0.12.0 (`<id>.<nonce>.<mark>`) wird über `older=` eine Fassung lang gelesen | Anmeldung über `login.sign_in` (Bremse des Moduls: Absender genau 30, Konto/Eingabe genau 5, eigener Topf je bekanntem Browser; wartet nur der Konto- oder Eingabetopf, 401 wie „falsch“, 429 nur bei vollem Absendertopf). Bestätigen mit Passwort zählt an `confirm:<Konto>`, Codes an `code:<Konto>`. Konten ohne eigenes Passwort: `provider_checks_factor` im Store |
| Zweiter Faktor | `routers/totp.py` über `factor` | Einrichten mit wartendem Geheimnis in der Datenbank (`totp_pending`), Bestätigen, Abschalten, neue Codes (10), Betreiber-Rücksetzen mit Übersicht und Haken „Passkeys auch entfernen“, „Geräte auch trennen“. Die wartende Anmeldung nach dem Passwort bleibt nexdiarys (`totp.start_pending`, Cookie `nexdiary_2fa`), Codes prüft das Modul (`factor.check_code`, schreibt `users.totp_last_step`); `h1:`-Codes von 0.12.0 gelten (gleicher Schlüssel) |
| Passkeys | `routers/passkeys.py` über `nexkonten.passkeys` | Schalter „Passkeys erlaubt“; Hinzufügen mit Passwort am Anfang (neu) oder wie 0.12.0 mit der Antwort; Optionen bleiben JSON-Text wie 0.12.0; fehlgeschlagene Passkeys zählen weiter am Absender und am Konto; „Hauptschlüssel mit Passkey bestätigen“ bleibt nexdiarys eigener Weg (`services/passkeys.py`) |
| Notfall | `python -m app.reset_link <Benutzername oder E-Mail> [--days 1\|7\|30]` | über `resets.server_reset_link` (`origin = server`), Aufruf und Name des Befehls wie bisher |
| Nothammer | `NEXDIARY_SECOND_FACTOR_OFF` | Warnung beim Start, `second_factor_off` in `/api/auth/me`, Hinweis oben auf den Kontoseiten |
| Verschlüsselung | unverändert | weder Name noch Passwort berühren `user_keys`; Test „Bestand“ und `test_konten.py` prüfen versiegelte Seiten nach neuem Passwort, beiden Linkarten und Umbenennen |

#### Oberfläche (Frontend)

Aussehen aus dem Bausatz `frontend/src/vendor/nexui` mit nexdiarys Farben (`--nexui-*` in `index.css` über `--accent`,
damit folgt der Bausatz allen fünf Paletten hell und dunkel; Avatar-Werte je hell und dunkel). Jeder Knopf der
Kontoseiten über `components/AccountButton.tsx` (Art und Symbol aus `BUTTONS`). Wortlaute `account.*` und `mail.*` aus
den Modulen (DE/EN/FR), Fehler über `accountErrorKey` mit `OLD_ACCOUNT_CODES` (`lib/errors.ts`).

| Bildschirm | Wo | Was |
|---|---|---|
| Einrichten, Anmelden, Code, Passwort vergessen, Neues Passwort, Einladung, Adresse bestätigen | `pages/AuthPages.tsx` (`/setup`, `/login`, `/forgot`, `/reset/<token>`, `/invite/<token>`, `/email/<token>`) | Felder nach `SCREENS`, Anmelden mit „Benutzername oder E-Mail“ (`autoComplete: 'username webauthn'`), Passkey, Anbieter; nexdiarys Stufen `setup` und `codes` bleiben |
| Sitzung abgelaufen | `components/SessionDialog.tsx`, `state/auth.tsx` | Dialog über der offenen Seite nach `sessionExpiredParts` |
| Mein Konto › Profil, Sicherheit | `pages/AccountPage.tsx`, `pages/settings/SecurityCards.tsx`, `accountPages.ts` | Teile aus `PAGES`, Felder untereinander, ein „Speichern“ mit einer Passwort-Rückfrage; Sicherheit mit „zuletzt geändert“, QR erneut abrufbar, Passkeys, „Angemeldete Geräte“, „Mail bei neuer Anmeldung“ (vorher unter Erinnerungen), danach die Anbieter; Hinweise Nothammer, Link vom Betreiber, „Diese Geräte haben noch Zugriff“. Die Sprache steht jetzt im Profil |
| Server › Konten | `pages/settings/AccountsTab.tsx`, `accountList.ts` | Liste nach `ACCOUNT_LIST`, Fenster „Verwalten“ nach `MANAGE_DIALOG` (`APP_CAPS`: alles außer `restore`); Haken **„KI erlaubt“** und **„Immich erlaubt“** als `OwnCheck` in **Rechte** (sofort, auch am eigenen Konto); „Überall abmelden“ und „Verknüpfung lösen“ nicht am eigenen Konto; Lösch-Rückfrage mit **Anzahl** der Tagebuchseiten und Fotos; darunter die Karten „Speicher je Person“, der Satz „Als Betreiber … siehst keine Einträge“ und „API-Tokens aller Konten“ |
| Server › Anmeldung, Mail | `SignInCards.tsx`, `ServerCards.tsx` (`MailCard`) | „Zweiten Faktor für alle verlangen“ mit dem Hinweis des Moduls, „Passkeys erlaubt“; Mailserver mit Absendername, letztem Erfolg/Fehler und Warnung ohne Verschlüsselung |

Tests: `nexkonten.test.ts`, `nexpost.test.ts`, `nexui.vendored.test.ts` (Vorlagen, ausgefüllt), `pages/accountPages.test.tsx`
und die angepassten Seiten-Tests. Playwright (Python, `frontend/e2e/*.py`, zentral auszuführen): `draft_on_leave.py`,
`nexoidc_e2e.py` auf die neuen Felder angepasst; die TS-Vorlage `nexoidc.spec.ts` ist entfernt (nexdiary hat kein
TS-Playwright).

#### Läufe (26.11.2026, auf den Modulen 1.0.0)

Backend `pytest -q -n 2` (mit `tests/nexkonten tests/nexoidc tests/nexpost` im selben Lauf): **1977 bestanden, 6
übersprungen**; `ruff` sauber; `sync.py check` für konten 1.0.0, oidc 1.1.2, post 1.0.0, ui 1.0.0 ok. Frontend
`vitest --maxWorkers=2`: **994 bestanden** (87 Dateien); `npm run lint` und `npm run build` sauber.

#### Offen

- Sichtprüfung im Browser, Playwright, Probe auf einer **Kopie** der Live-Datenbank samt Hauptschlüssel (Abschnitt 10).
- Mit 1.0.0 ins Modul gewandert und hier nur noch angebunden: Bremse beim Anmelden (`login.sign_in`), `NOT_ON_SELF`
  (kein eigener Filter mehr), „zuletzt geändert“ (`Account.password_changed_at`, `passwordChanged`), `ACCESS_KINDS`
  (`accessKindText`), `provider_checks_factor`; der Haken in `tests/conftest.py` für gleichnamige `conftest` ist weg
  (oidc 1.1.2).
- Mail „Neue Anmeldung“ (post 1.0.0): Browser auf System und Uhrzeit in der Zone der Person (`profile.timezone`),
  Knopf „Angemeldete Geräte ansehen“ zu `<öffentliche Adresse>/einstellungen/sicherheit` (ohne öffentliche Adresse
  kein Knopf), nie eine Netzadresse (`kontenpost.letter_of`). Der Web-Push sagt dasselbe (Browser auf System und Uhrzeit, kein
  Netz mehr; Entscheidung 26.11.2026).

## 0a. Das Wichtigste für den Umbau-Agenten (Plan)

1. **Der Test „Bestand“ hängt an Namen der App, nicht nur an Routen.** `tests/test_bestand.py` importiert
   `app.security.SESSION_COOKIE` und `brake`, `app.services.brakes`, `mailer`, `totp`, `vault` und ruft
   `brake.forget()`, `brakes.forget()`, `totp.forget()`, `totp.code_at(...)`; er fängt Mails über
   `monkeypatch.setattr(mailer, "_send", …)` und wartet höchstens 2,5 Sekunden auf die Mail von „Passwort vergessen“; er
   setzt `UPDATE users SET totp_last_step = 0`, um einen Code zweimal im selben 30-Sekunden-Schritt zu nehmen. Also:
   diese Namen bleiben (als dünne Hüllen um das Modul), `FactorStore.claim_step` schreibt weiter `users.totp_last_step`,
   und die Mail von „Passwort vergessen“ geht **sofort im Hintergrund über `mailer._send`** (nicht über die Outbox mit
   Minutentakt). `brake.forget()` und `totp.forget()` leeren dann auch `nexkonten.brake.BRAKE` und die wartenden
   Anmeldungen des Moduls; `tests/conftest.py` macht das zusätzlich vor jedem Test.
2. **Zweiter Faktor bleibt, wie er eingestellt ist.** Der Schalter heißt in nexdiary `two_factor_required` und steht
   heute **ab Werk an**, ohne Zeile in `settings`, solange ihn niemand gespeichert hat. Die Wanderung schreibt deshalb auf
   einer Datenbank **mit Konten** den heute wirksamen Wert als Zeile, bevor die Vorgabe auf `False` wechselt (neue
   Installationen: aus, Entwurf Teil 2). Konten nur über Anbieter und Sitzungen über einen Anbieter, der den Faktor selbst
   prüft (`trusts_second_factor`, `provider_checked`), werden weiter nie gezwungen.
3. **Alle Bestandsadressen zählen** (`email_confirmed = 1`), keine ist bewiesen (`email_proven = 0`, nexdiary kannte
   keinen Bestätigungslink). Doppelte Adressen (Fixture `kim`/`lou`) finden danach kein Konto mehr, per Benutzername geht
   der Link weiter an die eigene Adresse.
4. **Kontenliste neu aus konten 0.3.9 und ui 0.1.1**, ohne dass etwas verloren geht: Haken „KI erlaubt“ und „Immich
   erlaubt“ als `OwnCheck` in „Rechte“, Karte „Speicher je Person“ und der Satz „Als Betreiber … siehst keine Einträge“
   bleiben eigene Karten unter den Karten des Moduls. Schalter in Abschnitt 8.
5. **Rückweg auf 0.12.0 eine Fassung lang:** nexdiary kennt bisher nur nummerierte Schritte (0.12.0 verweigert Schema
   19). Vorschlag: die Ergänzungen wie in nexpaper als `ADDITIONS` ohne neue Schemanummer (nexpaper `db.py`,
   `ADDITIONS`, `ADDITIONS_ON`), sonst bleibt nur die Sicherung vor dem Schritt (Abschnitt 4).

## 1. Bestand heute (0.12.0, Schema 18)

### Datenmodell (`backend/app/models.py`)

| Tabelle | Was zum Konto gehört |
|---|---|
| `users` | `id`; `name` String 64 `unique`, immer klein (`accounts.check_name`, `NAME_PATTERN`); `display_name` (80, leer: der Name wird gezeigt); `whats_new_seen`; `role` (`operator`/`member`, mehrere Betreiber möglich); `sign_in` (`password`/`oidc`); `password_hash` (Argon2id); `email` (255, kein Index, **keine Bestätigung, keine Herkunft**); `oidc_subject` (Rückweg auf 0.6, nur geschrieben); `language`; `profile` (JSON, darin `notify_login`); `created_at`, `last_seen_at`; `failed_logins`, `locked_until` (5 Fehlversuche, 15 Minuten); `blocked_at`; `totp_secret_enc` (versiegelt mit dem Server-Geheimnis), `totp_recovery` (JSON-Liste `h1:` + HMAC-SHA256 mit `sha256(b"nexdiary-recovery-codes:" + server_key())`, ältere Einträge reines SHA-256), `totp_last_step`; `avatar` (WebP), `avatar_at`; `values_seeded`; `signed_in_before`; `passkey_handle` (zufällig); `ai_allowed`, `immich_allowed` (ab Werk an); `night_for`, `night_day`. **Kein `deleted_at`**: Löschen ist endgültig, samt Datenschlüssel |
| `auth_sessions` | `token_hash` (SHA-256), `account_id`, `created_at`, `expires_at`, `last_seen_at`, `ip`, `user_agent`, `uid` (32 hex), `remember`, `stage` (`full`/`setup`/`codes`), `provider_checked` |
| `invites` | `token_hash`, `email`, `created_by`, `created_at`, `expires_at` (1, 7, 30 Tage). Kein Name, kein Anzeigename |
| `password_resets` | `account_id`, `token_hash`, `created_by` (NULL: selbst angefordert **oder** Befehl auf dem Server), `created_at`, `expires_at` (24 Stunden fest). Höchstens einer je Konto |
| `passkeys` | `uid`, `user_id`, `credential_id` (eindeutig), `public_key`, `sign_count`, `name`, `created_at`, `last_used_at` |
| `user_keys` | Datenschlüssel je Person, verpackt mit dem Hauptschlüssel (`keys/master.key`) |
| `api_tokens`, `oidc_links`, `push_devices`, `shares`, `capsules`, `immich_links`, `family_answers`, Tage, Notizen, Fotos, Anhänge | an der Konto-ID |
| `settings` | `two_factor_required` (Vorgabe `True`), `password_login`, `public_url`, `smtp_host`/`port`/`security` (`starttls`/`tls`/`none`)/`user`/`password_enc`/`from`, `storage_per_person_gb` (5), `api_tokens_allowed` … Gelesen über `settings_service.get`: **ohne Zeile gilt `DEFAULTS`** |

Kein Gerätekoppeln, keine `/api/app/1`: nexdiary-ios ist eine Attrappe (Forgejo), es gibt keine iPhone-App im Einsatz.

### Dienste und Router

| Ort | Was |
|---|---|
| `services/accounts.py` | `by_name`, `check_name` (`invalid_account_name`, `name_taken`), `authenticate` (nur Name, Blindhash, Sperre am Konto, bekannter Browser kommt trotz Sperre herein, eine Prüfung je Konto nacheinander, Zählung zurück erst nach dem zweiten Faktor), Einrichtungscode (`NEXDIARY_SETUP_TOKEN`, sonst `XXXX-XXXX-XXXX` im Log, ohne Groß/Klein verglichen, `_setup_lock`), Einladungen (`accept_invite` übernimmt die Adresse der Einladung, ohne andere Konten zu fragen), `open_invites` (nur nicht abgelaufene) |
| `services/resets.py`, `routers/resets.py` | „Passwort vergessen“ `POST /api/auth/forgot` (`name`: Name oder Adresse, an **jede** Adresse bis `PER_MAIL = 5` Konten, 24 Stunden, im Hintergrund über `notices.later`, Bremse je Absender und je Eingabe); Link des Betreibers `POST /api/accounts/{id}/reset-link` (eigenes Passwort, Mail wenn Mailserver, öffentliche Adresse und Adresse da sind, sonst einmal gezeigt; **nicht für gesperrte**, nicht für sich selbst); Einlösen beendet Browser-Sitzungen und wartende Anmeldungen, der zweite Faktor bleibt |
| `reset_link.py` | Notfallbefehl `python -m app.reset_link <name>` (ohne Name: Liste), druckt den Link, 24 Stunden |
| `services/totp.py`, `routers/totp.py`, `deps.py` | Authenticator (SHA1, 30 s, 6 Ziffern), 10 Wiederherstellungscodes `xxxxx-xxxxx`, wartende Anmeldung im Speicher (Cookie `nexdiary_2fa`, Pfad `/api/auth`), Sitzungsstufen `setup` → `codes` → `full` (`SETUP_ONLY_PATHS`, `CODES_ONLY_PATHS`), `factor_missing`/`setup_required`, frische Anmeldung beim Anbieter 10 Minuten (`FRESH_MINUTES`) |
| `services/passkeys.py`, `routers/passkeys.py` | Passkeys immer erlaubt (kein Schalter), unter https oder auf localhost; `POST /api/auth/passkeys/confirm/begin` bestätigt eine Handlung (Hauptschlüssel sichern) per Passkey |
| `security.py` | Sitzung (Cookie `nexdiary_session` + Suffix, Pfad `/`; mit „Angemeldet bleiben“ `session_days` gleitend, sonst Browser-Cookie und höchstens 12 Stunden), `end_all_sessions` (nur Browser), Gerätecookie `nexdiary_device` mit **Konto-ID im Klartext** samt Signatur (bis 5 Konten je Browser, 365 Tage), Bremse je Absender (`addr:<ip>`, 5 frei, eigene Regel hinter unbekanntem Proxy) |
| `services/notices.py` | Mail **und Web Push** bei neuer Anmeldung (`profile.notify_login`, ab Werk an, höchstens einige je Stunde), bei Faktor-Rücksetzen und beim Lösen eines Anbieters durch den Betreiber |
| `services/mailer.py` | Einladung, Reset-Link, Bescheide; **nur englisch**; `_send(db, message)` ist die eine Stelle, die SMTP spricht |
| `services/avatars.py`, `services/pictures.py` | Bild hochladen (WebP, quadratisch), sichtbar für alle Angemeldeten |
| `routers/auth.py` | Einrichtung, Anmelden, `/auth/me`, Sitzungen, Passwort ändern, Profil (nur `display_name`, `_taken_by_another`: kein fremder Name oder Anzeigename), Sprache, Betreiber: Liste, Löschen, Abmelden, Sperren/Entsperren, Rechte (KI, Immich), Rolle |
| `deps.confirm_operator` | eigenes Passwort des Betreibers; **ein Betreiber nur über Anbieter wird gar nicht gefragt** |
| `services/oidc_store.py`, `vendor/nexoidc` 1.0.14 | Konten nur über Anbieter folgen der Adresse des Anbieters, nie auf eine, die ein anderes Konto hat |

### Frontend

`pages/AuthPages.tsx` (`SetupPage`: Code, „Name“, Passwort; `LoginPage`: „Name“ mit `autoComplete="username webauthn"`,
Passwort, „Angemeldet bleiben“, „Passwort vergessen?“, Passkey; Code-Schritt; `InvitePage`: „Name“, Passwort;
`ForgotPage`: „Name oder Mailadresse“; `ResetPage`), `pages/AccountPage.tsx` (Reiter Profil, Sicherheit, Aussehen,
Schreiben, Erinnerungen, KI, Verbindungen; Profilkarte: Bild, Anzeigename, darunter Name, Rolle, E-Mail nur lesend),
`pages/settings/SecurityCards.tsx` (`SecondFactorCard`, `PasskeysCard`, `DevicesCard`), `pages/settings/PushCards.tsx`
(Schalter „Bei neuer Anmeldung benachrichtigen“, `notify_login`), `pages/SettingsPage.tsx` mit
`pages/settings/ServerCards.tsx` (`AccountsCard`, `InviteDialog`, `StorageCard`), `SignInCards.tsx` (Schalter „Zweiten
Faktor verlangen“, beim Ausschalten mit Passwort). Eigene Bausteine (`Card`, `Button`, `Input`, `Dialog`, `Confirm`,
`Feedback`); Tailwind 4, lucide-react, `npm run lint` gibt es. Akzent Salbei `#5a7a52`, dazu vier weitere wählbare
Paletten je hell und dunkel (`index.css`).

## 2. Wo der Benutzername mehr ist als Anzeige (im Code geprüft)

| Stelle | Rolle des Namens | Bewertung |
|---|---|---|
| `services/accounts.py` `by_name`, `authenticate` | Anmelden nur über den Namen | ersetzen durch `login.authenticate` (`resolve_login`) |
| `routers/auth.py` `SetupIn`/`LoginIn`, `routers/invites.py` `AcceptIn`: `name` `max_length=64` | Feldlänge | Anmeldefeld auf **254** (sonst 422 statt `wrong_credentials` bei langer Adresse); Einrichtung und Einladung bleiben 64 |
| `routers/auth.py` `_taken_by_another` | Anzeigename ≠ fremder Name/Anzeigename | übernimmt `names.check_display_name` (Vergleich über `display_key`, auch gegen frühere Namen) |
| `services/resets.py` `accounts_for` | Name oder Adresse, bis 5 Konten | ersetzen durch `resets.forgot_in_background` (Regel 3) |
| `reset_link.py` | sucht nach dem Namen | über `resets.server_reset_link` (aktueller Name oder Adresse, die zählt) |
| `services/notices.py`, `mailer.py`, Logzeilen (`name=%s`), `logs.set_actor(account.name)` | Text, Protokoll | harmlos: alte Zeilen behalten den alten Namen, die neue Zeile zum Umbenennen nennt beide |
| `routers/totp.py` `provisioning_uri(…, name)`, `services/passkeys.py` `user_name` | Beschriftung im Authenticator bzw. Passwortmanager | harmlos: alte Einträge zeigen den alten Namen und gelten weiter (`passkey_handle` ist zufällig) |
| `routers/v1.py` `/api/v1/me` (`name`), `services/sharing.py`, `capsules.py`, `family.py` (`name` in Antworten), `book.py` (Name im Buch) | Anzeige, Momentaufnahme | harmlos; `/api/v1/me` bekommt zusätzlich `id` |
| `routers/apitokens.py` Liste aller Schlüssel (`names`) | Anzeige | harmlos |
| Teilen einzelner Tage (`/api/shared/{owner_id}/{date}`), Kapseln, Familienfrage, Immich, Web Push, Medien, Buch-PDF, Sitzungen, Tokens, Passkeys, OIDC-Verknüpfungen | an der ID | harmlos |
| **Verschlüsselung** (`services/vault.py`: AAD `nexdiary|user_keys|<id>`, Felder `nexdiary|<id>|<tabelle>|<spalte>|<zeile>`) | nichts aus Name oder Passwort | harmlos: Umbenennen und neues Passwort berühren keinen Schlüssel |
| `routers/auth.py` `delete_account` | Name wird sofort frei | **ändert sich** (Entwurf: alte Namen für immer reserviert, auch gelöschter Konten): beim Löschen kommt der Name als früherer Name ohne Konto in `former_names` |

Ergebnis: **Ein Umbenennen bricht in nexdiary nichts.** Benutzername ändern kommt gleich mit dem Umbau (selbst im Profil,
der Betreiber in der Kontenliste).

## 3. Store-Adapter: was er abbildet

Neue Datei `services/konten_store.py` (Vorlage nexnotes), eine Instanz je Anfrage über die Sitzung der Route.
`nexkonten.configure(AppConfig(app_name="nexdiary", setup_token=lambda: get_settings().setup_token,
logger_name="nexdiary.auth", error_codes=OLD_CODES, second_factor_off=…))`; `nexpost.configure(AppConfig(app_name=
"nexdiary", logo=<PNG>))`.

### `Store` (Konten, Einladungen, Links)

| Modul | nexdiary |
|---|---|
| `Account.id` | `users.id` (int) |
| `username` | `users.name` (Feldname der Schnittstellen bleibt `name`) |
| `display_name`, `language` | gleichnamig |
| `email` | `users.email` |
| `email_confirmed` (zählt) | neu `users.email_confirmed` |
| `email_proven` (bewiesen) | neu `users.email_proven` (nexdiary braucht es für nichts Eigenes; Mitteilungen gehen an eine Adresse, die zählt) |
| `email_source` | neu `users.email_source` (`provider` für eine Adresse, die einem Anbieter folgt) |
| `pending_email` | neue Tabelle `email_changes` |
| `offered_email`, `offered_email_provider`, `declined_email` | neue Spalten (0.3.3/0.3.4) |
| `has_password` | `sign_in == "password" and password_hash != ""` |
| `blocked` | `blocked_at is not None` (gelöscht gibt es nicht) |
| `operator` | `role == "operator"` |
| `picture` | `avatar_at` leer → `""`, sonst `avatar_source or "own"` |
| `find_by_username`, `find_by_email` | ohne Groß/Klein, alle Treffer, gesperrte eingeschlossen |
| `name_reserved`, `find_by_former_name` | neue Tabelle `former_names` (`name` klein eindeutig, `account_id` NULL für gelöschte Konten, `until`) |
| `display_name_taken` | über `names.display_key` gegen alle Anzeigenamen (wenige Konten, keine Schlüsselspalte nötig) |
| `add_account` | wie `create_with_password` über das ORM, `whats_new_seen` setzen; **kein** Datenschlüssel (entsteht beim ersten Bedarf, `vault.dek_for`) |
| `set_username` | Name setzen, alten in `former_names`, `Taken` bei Doppel (eindeutiger Index) |
| `set_email(id, address, *, confirmed, proven, source)` | die drei Spalten; Adresse leer → alle zurück |
| `check_password`, `set_password` | Argon2 der App (`security.hash_password`/`verify_password`, Blindhash `_dummy_hash`); `set_password`: Hash, `sign_in = password`, `failed_logins = 0`, `locked_until = NULL`; **Datenschlüssel bleibt** |
| `is_locked`, `note_failure`, `note_success` | `failed_logins`/`locked_until` (Grenze nach Entwurf 10, 15 Minuten); `note_failure(None)` schreibt gleich teuer in neue Tabelle `failed_unknown` (wie nexnotes) |
| `end_sessions` | Browser-Sitzungen aller Stufen, wartende Anmeldungen (`totp.forget_account` bzw. `factor.drop_waiting`), neuer `device_key` |
| `list_access`, `revoke_access` | API-Tokens und Passkeys (Web-Push-Geräte lesen nichts, sie bleiben unter „Erinnerungen“) |
| `second_factor` | `factor.state(store, id)`, aber `none` für Konten ohne eigenes Passwort (heute `provider_checks`) |
| `find_invite`, `consume_invite`, `accept_invite` | `invites`; `Invite.reusable` immer falsch; Rechte gibt es keine (Mitglied) |
| `start_/find_/consume_/drop_email_change` | `email_changes` |
| `start_reset`, `find_reset`, `consume_reset`, `drop_resets` | `password_resets` + neue Spalte `origin` |
| `claim_setup` | neue Tabelle `setup_claims` (eine eindeutige Zeile) statt `_setup_lock` |
| `notify` | `renamed`: Logzeile; `email_changed`, `password_set`: nichts Eigenes nötig |

### `FactorStore`, `PasskeyStore`, `SessionStore`, `PictureStore` (Teil 2)

| Modul | nexdiary |
|---|---|
| `totp_seed`, `set_totp` | `users.totp_secret_enc`, versiegelt wie heute (Server-Geheimnis, gleicher Kontext); ein Geheimnis von 0.12.0 wird gelesen |
| `claim_step` | **`users.totp_last_step`** (eine Anweisung, die nur vorwärts schreibt). Der Test „Bestand“ setzt genau diese Spalte zurück |
| `recovery_hashes`, `set_recovery`, `claim_recovery` | `users.totp_recovery` (JSON-Liste) |
| `recovery_key` | `sha256(b"nexdiary-recovery-codes:" + server_key()).digest()`: dann erkennt das Modul die `h1:`-Codes von 0.12.0 unverändert (gleiche Reinigung, klein) |
| `pending_totp`, `set_pending_totp` | neue Spalten `totp_pending` (versiegelt, eigener Kontext), `totp_pending_until` |
| `factor_required` | Einstellung `two_factor_required` |
| `passkeys_allowed` | neue Einstellung `passkeys_allowed` (Vorgabe an, wie heute) |
| `passkeys_of`, `find_passkey`, `add_passkey`, `claim_counter`, `remove_passkey(s)` | Tabelle `passkeys` unverändert |
| `user_handle` | `users.passkey_handle` |
| `add_session`, `session_by_hash`, `touch_session`, `set_stage`, `sessions_of`, `end_session`, `end_everywhere` | `auth_sessions`; `address` = `ip`, Bezeichnung aus `user_agent` (`sessions.describe_browser`); Stufen `setup` und `codes` bleiben Werte der Spalte `stage` |
| `device_key`, `renew_device_key` | neue Spalte `users.device_key` (zufällig, neu bei neuem Passwort, Sperre, Löschen) |
| `picture_of`, `set_picture`, `remove_picture` | `avatar`, `avatar_at`, neue Spalte `avatar_source` |
| Mail bei neuer Anmeldung je Person | `profile.notify_login` (fehlt = an), keine neue Spalte |

### `post`-Store (`services/post_store.py`, Vorlage nexnotes)

`mail_settings` aus `smtp_*` (Passwort mit dem Schlüssel der App öffnen, `security_of` für `starttls`/`tls`/`none`),
neu `smtp_sender_name`, `mail_last_*` (Einstellungen, Vorgabe leer), Outbox-Tabelle `mail_outbox`, Arbeiter jede Minute
(`NEXDIARY_DISABLE_BACKGROUND` beachten). Was nur nexdiary mailt (Erinnerungen, Bescheid bei gelöstem Anbieter) bleibt
in `mailer.py`.

## 4. Wanderung (nur ergänzend)

| Neu | Vorgabe für den Bestand | Bedeutung |
|---|---|---|
| `users.email_confirmed` | `1` (jede Bestandsadresse zählt, auch eine vom Anbieter: Entwurf „Bestand: Anbieteradresse“) | Anmelden, Passwort vergessen, Mitteilungen |
| `users.email_proven` | `0` | nexdiary kannte keinen Link |
| `users.email_source` | `''`, für `sign_in = 'oidc'` mit Adresse `'provider'` | Herkunft (aus dem Anmeldeweg abgeleitet) |
| `users.avatar_source`, `offered_email`, `offered_email_provider`, `declined_email` | `''` | |
| `users.device_key` | zufällig, beim Start für jede Zeile ohne Wert | Kennung bekannter Browser |
| `users.totp_pending`, `totp_pending_until` | `''`, NULL | halb eingerichteter Authenticator |
| `users.new_password_origin` (wie nexnotes) | `''` | „Der Betreiber hat dir einen Link geschickt“ bei der nächsten Anmeldung, „Diese Geräte haben noch Zugriff“ |
| `invites.display_name` | `''` | |
| `invites.mailed` | `0` | Einladung per Mail: Adresse beim Annehmen bewiesen (`proven`) |
| `password_resets.origin` | `'self'` wenn `created_by` NULL, sonst `'operator'` | |
| Tabellen `former_names`, `email_changes`, `setup_claims`, `failed_unknown`, `mail_outbox` | leer | |
| Index `lower(name)` eindeutig | erst nach Zählen (`GROUP BY lower(name) HAVING count(*) > 1`); im Bestand kann es kein Doppel geben, ein Doppel bricht den Start trotzdem nie ab | |
| Index `lower(email)` | **nicht** eindeutig | Doppel gibt es (`kim`/`lou`) |
| Einstellung `two_factor_required` | auf einer Datenbank mit Konten **und ohne Zeile**: Zeile mit `true` schreiben, danach Vorgabe in `DEFAULTS` auf `False` | laufende Installationen behalten ihre Einstellung |

**Mechanismus.** Heute gibt es in nexdiary nur nummerierte Schritte (`db.MIGRATIONS`, `PRAGMA user_version`, Sicherung
davor, Aufzeichnung in `tests/schema/`, Probe wie `tests/migration_probe_v18.py`); 0.12.0 verweigert eine Datenbank mit
Schema 19. Für den Rückweg „eine Fassung lang“ (Entwurf, Bestand Regel 10) schlage ich vor, alles oben als `ADDITIONS`
ohne neue Schemanummer zu bauen, wie nexpaper es seit 1.1.0 tut (`nexpaper/backend/app/db.py`: `ADDITIONS`,
`ADDITIONS_ON`, Aufzeichnung unter `tests/schema/released/`): 0.12.0 startet dann weiter auf der Datenbank (es schreibt
nur Namen klein, kennt die neuen Spalten nicht und lässt sie stehen). Geht das nicht, bleibt Schritt `_v19` mit
Sicherung, und der Rückweg heißt „Sicherung vor dem Schritt einspielen“; dann gehört das in den Hinweis zur Fassung.

## 5. Routen

**Feldnamen und Fehlerkennungen bleiben.** Antworten bekommen nur Felder dazu. **Keine Route fällt weg**, also auch
keine 410: der Betreiber setzt in nexdiary schon heute kein Passwort selbst.

| Route | Heute | Künftig |
|---|---|---|
| `GET /api/setup` | `needs_setup`, `code_required`, `signed_in`, `version`, `min_password` | gleich |
| `POST /api/setup` | `name`, `password`, `language`, `code` | `setup.setup`; dazu `display_name` (Pflicht; fehlt das Feld, nimmt die Route den Namen, wie bei alten Einladungen), `email`, `password_confirm` (nur geprüft, wenn geschickt); `language` bleibt angenommen und gilt als Sprache des Browsers |
| `GET /api/auth/methods` | `password`, `providers`, `passkeys`, `forgot` | dazu `passkeys` nach dem neuen Schalter |
| `POST /api/auth/login` | `name` (64), `password`, `remember` → Konto oder `{second_factor, totp, passkey}` | `name` bis 254; Bremse `BRAKE.claim(login.attempt_key(...), browser=sessions.known_mark(...))`, dann `login.authenticate(..., known_browser=…)`; Antworten unverändert; gesperrt nach richtigem Passwort `403 account_blocked`; `password_login_off` bleibt Sache der Route |
| `POST /api/auth/login/totp`, `/cancel` | `code` | über `factor.finish_waiting` bzw. `check_code`; Cookie `nexdiary_2fa` bleibt |
| `POST /api/auth/setup/done`, `/setup/codes` | Stufe `codes` | bleiben (Codes nach `factor.confirm_totp` → `show_codes`, dann `sessions.finish_setup`) |
| `POST /api/auth/passkey/begin`, `/auth/passkey`, `/auth/passkeys*`, `/auth/passkeys/confirm/begin` | | über `nexkonten.passkeys`; Hinzufügen mit Passwort bzw. frischer Anmeldung; `confirm/begin` bleibt nexdiarys eigener Weg für „Hauptschlüssel sichern“ |
| `POST /api/auth/forgot` | `name`, 202 `{"ok": true}`, ohne Mailserver 409 `reset_off` | `resets.forgot_in_background(..., later=notices.later, sender=brake.client_address(...))`; Link **1 Stunde**; Antwort und `reset_off` bleiben; 429 `too_many_attempts` ab der elften Anfrage eines Absenders |
| `GET /api/reset/{token}` | `name`, `min_password` | `reset_state`; Felder bleiben |
| `POST /api/reset/{token}` | `password` → **204** | `use_reset`; **bleibt 204** (der Test „Bestand“ prüft es). Was noch Zugriff hat, zeigt die App bei der nächsten Anmeldung (`GET /api/auth/access`, wie nexnotes) |
| `POST /api/accounts/{id}/reset-link` | `current_password` → `{sent, email, link, expires_at}` | `resets.reset_link`; dazu `days` (1/7/30, ab Werk 1) und `send`; **auch für gesperrte Konten** (Sperre bleibt); Mail nur an eine Adresse, die zählt; Link ohne öffentliche Adresse über `request_base` |
| `PUT /api/me/profile` | `display_name` | dazu `name`, `email`, `password` (ein Knopf Speichern; Benutzername und E-Mail nur mit Passwort bzw. frischer Anmeldung). Antwort `account_view`. Der Test „Bestand“ schickt `{"display_name": "", "name": …, "password": …}` |
| neu `POST /api/me/email/resend`, `DELETE /api/me/email/pending`, `GET/POST /api/email/{token}` | – | Bestätigungslink (Pfade wie nexnotes) |
| neu `POST /api/oidc/me/address`, `DELETE /api/oidc/me/address` (wie nexnotes) | – | angebotene Anbieteradresse übernehmen (`take_offered_email`, mit Passwort) bzw. „Nein, danke“ (`dismiss_offered_email`) |
| `PUT /api/me/preferences` (`notify_login`) | Schalter unter „Erinnerungen“ | bleibt (der Schalter sitzt künftig unter Sicherheit und schreibt weiter `notify_login`); `PUT /api/me/new-sign-in-mail` wie nexnotes darf dazukommen |
| `GET /api/auth/me` | Konto, `mail`, `session_stage`, … | dazu `email_confirmed`, `email_pending`, `offered_email`, `offered_email_provider`, `factor_state`, `second_factor_off`, `former_name` |
| `GET /api/auth/sessions`, `DELETE /api/auth/sessions/{uid}`, `POST /api/auth/logout-all` | | über `sessions.listing`/`sign_out`/`sign_out_everywhere`; Felder bleiben, `device` heißt „Browser auf System“ |
| neu `GET /api/auth/access`, `POST /api/auth/access/disconnect`, `POST /api/auth/access/seen` | – | „Diese Geräte haben noch Zugriff“, „Alle trennen“ |
| `PUT /api/auth/password`, `POST /api/auth/totp/*` | | Bestätigen über das Modul (Bremse `confirm:`), `disable_totp`, `new_codes` |
| `POST /api/invites` | `days`, `email`, `send` | dazu `display_name`; `invite_values(..., request_base=…)`; Mail nur mit öffentlicher Adresse (wie heute, `public_url_missing`) |
| `GET /api/invites` | offene | **auch abgelaufene** (Feld `expired`), dazu `display_name` |
| `GET /api/invite/{token}` | `min_password`, `signed_in_as` | dazu `display_name`, `name` (Vorschlag), `email` aus `invite_form` |
| `POST /api/invite/{token}` | `name`, `password` | `accept_invite`; dazu `display_name`, `email`, `password_confirm`; fehlt `display_name`, ist es die Anfrage von 0.12.0: `older_request=True`, Adresse aus der Einladung |
| `GET /api/accounts` | Konto ohne `profile`, `locked`, `blocked`, `has_password`, `providers` | dazu `email_confirmed`, `email_duplicate`, `pending_email`, `self` |
| neu `PUT /api/accounts/{id}/name`, `PUT /api/accounts/{id}/display-name`, `DELETE /api/accounts/{id}/email` | – | Betreiber, eigenes Passwort (Pfade wie nexnotes) |
| `DELETE /api/accounts/{id}`, `block`, `unblock`, `role`, `totp/reset` | `current_password` | bleiben; Faktor-Rücksetzen über `factor.reset_overview`/`operator_reset` mit `disconnect_devices`, `remove_passkeys`; Übersicht `GET /api/accounts/{id}/totp/reset` (wie nexnotes) |
| `POST /api/accounts/{id}/sign-out` | ohne Passwort | bleibt ohne Passwort (Modul: Rückfrage `ask`) |
| `PUT /api/accounts/{id}/permissions` | `ai_allowed`, `immich_allowed` | unverändert (Haken ohne Rückfrage) |
| `GET/PUT /api/settings` | | dazu `passkeys_allowed`, `smtp_sender_name`, `mail_last_*` |
| `GET /api/v1/me` | `name`, `display_name`, `level`, `version` | dazu `id` |
| `python -m app.reset_link <name>` | Name | bleibt als Befehl (Name und Aufruf stehen im README), ruft `resets.server_reset_link`; nimmt Benutzername oder E-Mail, ohne Argument die Liste; `--days 1/7/30` |

**Alte Fehlerkennungen** (`OLD_CODES` an `AppConfig.error_codes`, im Frontend `accountErrorKey(code, …)` zurück):
`username_invalid` → `invalid_account_name`, `username_taken` → `name_taken`, `email_invalid` → `invalid_email`,
`fresh_sign_in_needed` → `sign_in_again`. Bleiben unverändert: `wrong_credentials`, `wrong_password`,
`setup_code_wrong`, `already_set_up`, `invite_invalid`, `reset_invalid`, `reset_off`, `invalid_days`,
`display_name_taken`, `password_too_short`, `password_login_off`, `account_blocked`, `use_account_page`,
`too_many_attempts`. `display_name_invalid` und `display_name_too_long` kommen nicht mehr vor (das Modul bereinigt
Unsichtbares und kürzt). Neu vom Modul: `invite_expired`, `reset_expired`, `email_link_*`, `email_taken`,
`display_name_empty`, Teil-2-Kennungen.

## 6. Teil 2 gegen den heutigen Stand

| Teil | Heute in nexdiary | Mit dem Modul | Sichtbar anders |
|---|---|---|---|
| **Zweiter Faktor** | Pflicht für Passwort-Konten, ab Werk an, Schalter „Zweiten Faktor verlangen“ (Ausschalten mit Passwort); Konten nur über Anbieter nie gezwungen; Anbieter mit „prüft selbst“ | `factor` mit Schalter `factor_required` = `two_factor_required`; **Bestand behält seinen Wert** (Abschnitt 4), neue Installationen aus; Passkey zählt als zweiter Faktor (heute schon); Codes werden beim Anmelden sofort gezeigt (heute schon, Stufe `codes`); halb eingerichteter Authenticator überlebt einen Neustart; Betreiber-Rücksetzen mit Haken „Passkeys auch entfernen“ und „Geräte auch trennen“ | neue Installation verlangt keinen Faktor; Hinweis am Schalter `account.factorRequiredSwitchHint`; Nothammer `NEXDIARY_SECOND_FACTOR_OFF` neu (Warnung beim Start, Hinweis in „Mein Konto“) |
| **Passkeys** | immer erlaubt | Schalter „Passkeys erlaubt“ (ab Werk an), Hinzufügen nur mit Passwort bzw. frischer Anmeldung (**5 statt 10 Minuten**) | ein Schalter mehr |
| **Sitzungen** | Liste mit Abmelden je Eintrag, „Angemeldet bleiben“ (30 Tage gleitend, sonst 12 h), „Überall abmelden“ (Browser) | `sessions`; Liste „Angemeldete Geräte“, „Überall sonst abmelden“ (Browser; gekoppelte Geräte gibt es nicht) | Wortlaute |
| **Bekannter Browser** | Cookie `nexdiary_device` mit Konto-ID im Klartext (signiert) | `sessions.mark`/`known_mark` mit `device_key`; das alte Format über `older=` **eine Fassung lang** lesen (sonst gälte jeder Browser als neu: Mail „Neue Anmeldung“ und Sperre ohne Ausnahme) | nichts |
| **Bremse** | je Absender 5 frei (eigene Regel hinter unbekanntem Proxy), Sperre am Konto nach 5 | `brake.BRAKE`: Absender 30 frei, Konto oder Eingabe 5 frei, dann 5 s verdoppelt; Türen `confirm:`, `code:`, `mail:`, `forgot:`; Sperre am Konto nach **10** (Entwurf), 15 Minuten. `deps.address_guard`/`reauth_*` fallen weg bzw. zählen an den Türen des Modules. „Einladung mit belegtem Namen“ (`invite-name:`, 8) und Einladungsmails je Stunde (`invite-mail:`) bleiben App-Bremsen | mehr Versuche je Absender, eine Sperre erst nach 10 |
| **Mail** | `mailer.py`, nur englisch, sofort | `post`: Outbox mit Wiederholung, Absendername, Warnung ohne Verschlüsselung, Text und HTML mit Logo, Sprache des Kontos (DE/EN/FR). **Ausnahme „Passwort vergessen“:** sofort im Hintergrund über `mailer._send` (Test „Bestand“; der Link fällt bei einem Fehler weg, wie das Modul es will) | Mails deutsch, englisch oder französisch, mit Logo |
| **Mail bei neuer Anmeldung** | Mail **und Web Push**, Schalter unter „Erinnerungen“ | Mail über `post` (`new_sign_in`, „Browser auf System“); Web Push bleibt nexdiarys Zusatz am selben Schalter; Schalter wandert unter **Sicherheit** (`SECTIONS.security`) | Ort des Schalters |
| **Profilbilder** | WebP quadratisch, alle Angemeldeten sehen sie | `avatars` (WebP 256, Grenzen, zwei Decoder), Bilder von 0.12.0 bleiben; Anbieterbild nur ohne Bild (oidc 1.1.0) | neues Bild 256 px |
| **Notfallbefehl** | `python -m app.reset_link <name>` | gleicher Aufruf, `server_reset_link` (`origin = server`) | nimmt auch eine E-Mail |

## 7. Oberfläche aus dem Bausatz `ui`

`python bauplaene/ui/tools/sync.py copy` nach `frontend/src/vendor/nexui/`, `konten`/`post`/`oidc` nach
`frontend/src/vendor/…`. CSS-Variablen `--nexui-*` (auch `--nexui-avatar-saturation`, `-lightness`, `-text`) aus den
Tokens von `index.css`, **je Palette hell und dunkel** (fünf Akzente). Knöpfe der Kontoseiten nur über einen Helfer aus
`BUTTONS` (wie nexnotes `AccountButton`). i18next: `defaultVariables: { ...oidcVariables('nexdiary'),
...kontenVariables('nexdiary') }`, `postVariables`. vitest-Vorlagen `nexkonten.test.ts`, `nexpost.test.ts`,
`nexui.test.tsx` mit `APP_RENDER`, `APP_PAGES`, `APP_CAPS`, `APP_OWN`; `@testing-library/dom`, jsdom.
`screenFields('login', { autoComplete: { login: 'username webauthn' } })` hält den Passkey-Vorschlag des Browsers.

| Bildschirm | Heute | Künftig | Sichtbar anders |
|---|---|---|---|
| **Einrichtung** | Code, „Name“, Passwort | `SETUP_PAGE`: Code, Anzeigename, Benutzername (folgt), E-Mail, Passwort, Passwort wiederholen; keine Sprache; danach Faktor, falls verlangt | vier Felder mehr, Untertitel aus dem Modul |
| **Anmelden** | „Name“, Passwort, Angemeldet bleiben, Passwort vergessen?, Passkey | „Benutzername oder E-Mail“, Passwort, „Angemeldet bleiben“, `account.forgot`, „Mit Passkey anmelden“, „oder“, Anbieter; Fehler `account.wrong` | Beschriftung, Fehlertext |
| **Code** | eigener Schritt | gleich; Dialog „Sitzung abgelaufen“ nach `sessionExpiredParts` | nichts |
| **Passwort vergessen** | „Name oder Mailadresse“ | „Benutzername oder E-Mail“, `account.forgotSent`; ohne Mailserver `account.forgotNoMail` | Wortlaute, Link 1 Stunde |
| **Neues Passwort** | zwei Felder, Satz mit Name, „Dein zweiter Faktor bleibt.“ | gleich, Passwort wiederholen | nichts |
| **Einladung** | „Name“, Passwort | Anzeigename, Benutzername (Vorschlag), E-Mail, Passwort zweimal, „oder“, Anbieter | drei Felder mehr |
| **Adresse bestätigen** | – | neue Seite `/email/:token` (wie nexnotes `EmailPage`) | neu |
| **Profil** (Reiter Profil) | Bild, Anzeigename; Name, Rolle, E-Mail nur lesend | `PAGES.profile`: Bild („Profilbild hochladen“), Anzeigename, Benutzername (mit Regeln, früherer Name klein), E-Mail (wartend mit „Link nochmal schicken“/„Zurücknehmen“), angebotene Adresse, Sprache, Rolle klein; **ein Knopf Speichern**, Passwort-Rückfrage bei Benutzername oder E-Mail | Benutzername und E-Mail werden Felder |
| **Sicherheit** (Reiter Sicherheit) | Faktor, Passkeys, Passwort, Anbieter, Geräte | `PAGES.security`: Passwort, Zweiter Faktor („An“/„Aus“), Wiederherstellungscodes, Passkeys, „Angemeldete Geräte“ mit „Überall sonst abmelden“, „Mail bei neuer Anmeldung“; danach nexdiarys eigene Teile (Anbieter) über `pageOrder` | Reihenfolge, Wortlaute |
| **Kontenliste** | Liste mit Drei-Punkte-Menü | Abschnitt 8 | ganz neu |
| **Einladen** | Gültig für, Mailadresse, Senden | `INVITE_DIALOG`: E-Mail, Anzeigename, Gültigkeit, „Per Mail senden“ nur mit Mailserver und Adresse, danach der Link | ein Feld mehr |

Wortlaute: Namensraum `account` und `mail` aus den Modulen (DE/EN/FR; nexdiary liefert heute DE/EN, Französisch kommt
für diese Teile mit). Alte Schlüssel (`auth.name*`, `auth.forgot.label`, `me.profile.name`, `server.confirm.*` der
Kontenliste, `server.newPassword`, `server.givePassword`, `invite.*` …) fallen weg, sobald nichts sie mehr liest.

## 8. Kontenliste nach konten 0.3.9

Aufbau aus `ACCOUNT_LIST`, `MANAGE_DIALOG`, `accountActions`, `ACCOUNT_FACTS`, `INVITE_DIALOG`, `RESET_LINK_DIALOG`,
`OPEN_INVITES` mit `Card`, `Rows`, `Row` (`lead`/`sub`), `Avatar`, `Badge`, `Dialog`, `Facts`, `ButtonGroup`,
`CheckboxRow`, `ConfirmDialog`. Keine Tabelle, kein Drei-Punkte-Menü.

**Schalter** (`AccountCaps`, nach dem Umbau):

| `rename` | `roles` | `emailRemove` | `resetLink` | `factorReset` | `signOut` | `unlink` | `blocking` | `remove` | `restore` |
|---|---|---|---|---|---|---|---|---|---|
| ✓ (neu) | ✓ | ✓ (neu) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – |

(Die Tabelle in `konten/README.md`, „Was ist neu in 0.3.9“, nennt den Stand vor dem Umbau.)

**`ListedAccount`** aus `GET /api/accounts`: `id`, `username` = `name`, `displayName`, `email`, `emailConfirmed`,
`emailDuplicate`, `operator` = `role == 'operator'`, `self`, `hasPassword` = `has_password`, `authenticator` =
`totp`, `passkeys`, `providers` (aus `providers`), `blocked`, `blockedAt`, `locked`, `lastSeenAt`, `picture` = Adresse
des Bilds mit `?v=`; `deletedAt`/`purgeAt` gibt es nicht.

**Heute → künftig, nichts geht verloren:**

| Heute | Künftig |
|---|---|
| Zeile: Bild, Anzeigename, Name klein daneben, „Rolle · Anmeldung · mit zweitem Faktor · gesperrt · vorübergehend gesperrt“, Anbieter-Marken | Zeile: Bild, Anzeigename, Marken (Betreiber, Du, Zweiter Faktor, Gesperrt, Vorübergehend gesperrt, Adresse doppelt, je Anbieter), klein „Benutzername · E-Mail“; Rolle und Anmeldeweg als Angaben im Fenster |
| Knopf „Link zum Zurücksetzen schicken“ / „Link für ein Passwort schicken“ (Konto nur über Anbieter) | „Zugang“: `account.resetLink` mit `RESET_LINK_DIALOG` (Gültigkeit 1/7/30, ab Werk 1 Tag; per Mail oder einmal gezeigt); für Konten ohne Passwort heißt es ein erstes Passwort (nur bei Passwort-Anmeldung an) |
| Menü: Rolle, Verknüpfung lösen je Anbieter, Zweiten Faktor entfernen (nur mit Faktor), Überall abmelden, Sperren/Entsperren, Konto löschen | Knöpfe aus `accountActions` in Ändern/Zugang/Beenden; „Zweiten Faktor zurücksetzen“ mit `factorResetParts` (Passkeys auch entfernen, Geräte auch trennen) |
| Haken „KI erlaubt“, „Immich erlaubt“ unter jeder Zeile, sofort gespeichert | `OwnCheck` in **Rechte** (`ai_allowed`, `immich_allowed`), sofort gespeichert, ohne Rückfrage; Satz `server.permissionsHint` als Hinweis der eigenen Karte unten |
| – | neu: „Anzeigenamen ändern“, „Benutzernamen ändern“, „Adresse entfernen“ (Ändern) |
| Am eigenen Konto: keine Knöpfe, aber die Haken | `NOT_ON_SELF` (Rolle, Sperren, Löschen, Passwort-Link, Faktor zurücksetzen); Haken auch am eigenen Konto |
| Rückfragen: eigenes Passwort für alles außer „Überall abmelden“ | `MANAGE_CONFIRM`: Passwort für alles, was ändert oder beendet; „Überall abmelden“ und „Einladung zurücknehmen“ nur Rückfrage; Haken sofort |
| Löschen: „Das Konto wird mit allem gelöscht … lässt sich nicht zurückholen“ | `account.askRemove`, dann `removeLines(CAPS)` → „Das lässt sich nicht rückgängig machen.“ Lösch-Zahlen hat nexdiary heute keine (Frage 2) |
| Offene Einladungen unter der Liste, „Zurücknehmen“ ohne Rückfrage | `OPEN_INVITES`: Adresse, „Gilt bis“ bzw. „Abgelaufen“ (abgelaufene bleiben sichtbar), „Zurücknehmen“ mit Rückfrage |
| Karte „Speicher je Person“ (`StorageCard`) unter der Liste | bleibt eigene Karte unter den Karten des Moduls |
| Satz „Als Betreiber verwaltest du Konten, aber du siehst keine Einträge …“ (`server.accountsHint`) | Untertitel der Liste ist jetzt `account.accountsCount`; der Satz kommt in eine eigene kleine Karte (oder als Text der Speicher-Karte) unter der Liste |

Eigene Angaben (`FactShown`) hat nexdiary keine. Der Satz zum Faktor-Rücksetzen („Für ein verlorenes Handy …, die
Person bekommt Bescheid“) wird durch `factorResetHint` des Moduls ersetzt; der Bescheid per Web Push bleibt
nexdiarys Zusatz.

## 9. Verschlüsselung

Unverändert: Hauptschlüssel (`keys/master.key` bzw. `NEXDIARY_MASTER_KEY_FILE`), Datenschlüssel je Person in
`user_keys`, Felder mit AAD aus ID, Tabelle, Spalte, Zeile. Weder Name noch Passwort gehen in einen Schlüssel. Folgen:
`set_password` (Link vom Betreiber, Link per Mail, Notfallbefehl) und `set_username` fassen `user_keys` nicht an;
`add_account` legt keinen Datenschlüssel an. Konto löschen entfernt den Datenschlüssel weiter endgültig (CASCADE,
`vault.shred_leftovers`). Der Test „Bestand“ prüft: jede versiegelte Seite öffnet sich nach dem Start, nach beiden
Arten Link und nach dem Umbenennen, und der geteilte Tag öffnet sich für Erika.

## 10. Test „Bestand“

`backend/tests/test_bestand.py` mit `tests/bestand/bestand-0.12.0.sql.gz` und `bestand-0.12.0.json` (gebaut von 0.12.0,
Hauptschlüssel aus `fixture_key()`, nie im Repo). Start:

    cd backend && .venv/Scripts/python -m pytest tests/test_bestand.py -q

Prüft (grün heute): Start ergänzt nur (Spalten, Zeilen in `users`, `auth_sessions`, `invites`, `password_resets`,
`oidc_links`, `api_tokens`, `days`, `shares`, `user_keys`, Schema nicht kleiner); Konten wie vorher; Anmelden mit Name
(auch groß), Passwort und Code; Wiederherstellungscode; falsches Passwort `401`, gesperrt `401` oder `403`; Anbieter;
offene Sitzung; API-Token; jede versiegelte Seite; geteilter Tag; Link des Betreibers und Link per Mail (je `204`) ohne
Verlust; offene Einladung mit dem Formular von 0.12.0 (`name`, `password`, Adresse aus der Einladung); „Passwort
vergessen“ mit eindeutiger Adresse (groß geschrieben) und per Name bei doppelter Adresse; doppelte Adresse meldet
niemanden an.

Strikte `xfail` (`KOMMT`), die mit dem Umbau grün werden und deren Marker dann weg müssen: Anmelden mit eindeutiger
Adresse; doppelte Adresse bekommt keinen Link; umbenanntes Konto behält Tagebuch und Freigaben
(`PUT /api/me/profile` mit `name` und `password`).

Was er festlegt (Abschnitt 0, Punkt 1): Namen `security.brake`, `services.brakes`, `totp.forget`, `totp.code_at`,
`mailer._send`, Spalte `totp_last_step`, Routen und Felder von 0.12.0, Antwort `{"second_factor": …}` beim Anmelden,
`204` beim Einlösen. **Nichts in der Datei wird angepasst**, nur die `KOMMT`-Marker gehen.

Vor dem Aufspielen dieselbe Probe auf einer **Kopie** der Live-Datenbank samt ihrem Hauptschlüssel, nie auf der
laufenden: doppelte Adressen zählen (`SELECT lower(email), count(*) FROM users WHERE email <> '' GROUP BY 1 HAVING
count(*) > 1`), Namen ohne Groß/Klein zählen, ob `two_factor_required` eine Zeile hat.

## 11. Reihenfolge beim Bau

1. Module kopieren (`sync.py copy` für `konten`, `oidc`, `post`, `ui`), `requirements.txt` (`httpx==0.28.1`, Pillow
   ≥ 12, `webauthn==3.0.1`), `check`.
2. Wanderung (Abschnitt 4) mit Aufzeichnung, Store-Adapter, Vertragsadapter `tests/nexkonten_adapter.py` und
   `nexpost_adapter.py` (Vorlage nexnotes; `blocking=True`, `required_second_factor=True`, `reusable_invites=False`,
   `legacy()` mit der Datenbank von 0.12.0), Vertragstests grün.
3. Anmelden, Code, Passkey, Einrichtung, Einladung, „Passwort vergessen“, Links, Notfallbefehl über das Modul, je mit
   Sitzungsstufe des zweiten Faktors; Hüllen für die Namen des Tests „Bestand“; `KOMMT` für Adresse und Regel 3 weg.
4. Profil (Benutzername, Adresse mit Bestätigung, angebotene Adresse), Sicherheit, Betreiber-Routen; letztes `KOMMT` weg.
5. `post` (Outbox, Arbeiter, Mailserver-Karte), OIDC 1.1.0 (`clean_name`, `name_taken`, Anzeigename, Bild im Faden,
   `provider_email`).
6. Oberfläche aus `ui` (Abschnitte 7 und 8), Playwright-Texte anpassen (nicht ausführen), `npm run lint`.
7. README: `NEXDIARY_SECOND_FACTOR_OFF`, `NEXDIARY_SETUP_TOKEN` mindestens 16 Zeichen, Anmelden mit E-Mail, Link 1 Stunde.

## 12. Risiken

1. **Bestand-Test über App-Namen** (Abschnitt 0): Wer `mailer._send`, `security.brake`, `services.brakes` oder
   `totp_last_step` wegräumt, macht ihn rot, ohne dass am Verhalten etwas falsch wäre.
2. **Zweiter Faktor:** fehlt die Zeile `two_factor_required` beim Bestand und wechselt die Vorgabe, verlangt eine
   laufende Installation plötzlich keinen Faktor mehr. Eigener Test auf einer Datenbank ohne die Zeile.
3. **Bekannter Browser:** ohne `older=` gälte nach dem Update jeder Browser als neu (Mail „Neue Anmeldung“ an alle,
   Sperre trifft auch den Besitzer).
4. **Doppelte Adressen** finden kein Konto mehr; wer bisher den Link per Adresse bekam, nimmt den Benutzernamen.
5. **Link per Mail nur noch eine Stunde** (heute 24); in den Hinweis zur Fassung.
6. **Sitzungsstufen:** jede Route, die eine Sitzung startet (Einrichtung, Einladung, Link, Anbieter), richtet sich nach
   `next`; vergisst eine die Stufe, käme ein Konto ohne Faktor in die volle Sitzung. Test je Weg.
7. **Hauptschlüssel:** die Probe auf der Kopie braucht den echten Schlüssel; er gehört nie in eine Datei des Repos.

## 13. Was sich gegenüber dem Plan vom 24.11. geändert hat

| Damals offen oder anders | Jetzt |
|---|---|
| N1 Anzeigename eindeutig | im Modul (`display_name_taken`, `display_key`), Code `display_name_taken` |
| N2 Anmeldefeld 254, `autoComplete` mit `webauthn` | im Modul (254; `screenFields(…, { autoComplete })`) |
| N10 Link ohne Handelnden | `server_reset_link`, `origin = server` |
| N11 Sitzungsstufe nach Einrichtung, Einladung, Link | `next` aus `common.next_step` |
| N12 „Passwort vergessen“ 24 h | entschieden: 1 Stunde; Betreiber-Link und Einladung 1/7/30 wählbar |
| L5 „Name sofort frei“ | entschieden: alte Namen für immer reserviert, auch gelöschter Konten |
| Betreiber ohne Passwort wird nicht gefragt | frische Anmeldung beim Anbieter, höchstens 5 Minuten |
| Bestandsadresse vom Anbieter | zählt (Entwurf „Bestand“), Herkunft getrennt |
| Teil 2 | ganz neu in diesem Plan (Abschnitt 6) |
| Kontenliste, Bausatz `ui` | ganz neu (Abschnitte 7, 8) |
| Neues Passwort beendet auch API-Tokens? | entschieden: nein; „Diese Geräte haben noch Zugriff“ mit „Alle trennen“ |

## 14. Funde am Modul (nicht hier behoben)

1. **Bremse am Konto gegen Sperre nach 10:** Der Topf `account:<id>` lässt 5 Fehlversuche frei und bremst ab dem
   siebten mit 429; die Sperre am Konto nach 10 (Entwurf Teil 2) wird damit nur bei langsamem Raten erreicht. Für
   nexdiary unkritisch, in nexpaper hält der Test „Bestand“ die Zahl fest (dort beschrieben).
2. **„Passwort vergessen“ und Outbox:** `forgot_in_background` erwartet, dass `send` bei einem Fehler wirft (dann fällt
   der Link weg). Eine App, die in die Outbox von `post` legt, wirft nie; der Link bliebe stehen, obwohl die Mail
   aufgegeben wird. `SCHNITTSTELLE.md` sollte sagen: dieser Weg sendet sofort.
3. **Anbieter prüft den zweiten Faktor selbst:** nexdiary (und nexpaper) kennen je Anbieter „prüft selbst“ und
   Sitzungen mit `provider_checked`; `factor.state` und `next_step` kennen das nicht (sie fragen nur das Konto). Die App
   hält es in ihrem OIDC-Weg; das Modul könnte es als Fähigkeit führen.
4. **Ältere Antworten auf „abgelaufen“:** `invite_expired`, `reset_expired`, `email_link_expired` sind neue Kennungen,
   wo Apps bisher nur `*_invalid` kannten. Über `error_codes` lassen sie sich auf die alten abbilden, aber
   `accountErrorKey` kann dann nicht mehr zwischen beiden unterscheiden.
5. **Tabelle der Schalter** in `konten/README.md` („Was ist neu in 0.3.9“) zeigt für nexdiary `rename` und
   `emailRemove` als „–“; nach dem Umbau sind beide da (Entwurf: Betreiber ändert Namen, entfernt Adressen).

6.–9. (konten 1.4.0: ui ≥ 1.6.0, Konten ohne Passwort bzw. nur mit Passkey, `RemainingAccess` bei leerer Liste,
   Kopieren über http) sind im Modul behoben (09be939, 722cad5) und hier nachgezogen.

## 15. Offene Fragen (entscheidet der Besitzer der Apps)

1. **Wie weit soll das neue Aussehen in nexdiary gehen?** nexdiary hat „Mein Konto“ und „Einstellungen“ noch als Reiter.
   Der Entwurf sagt, die Einstellungsseiten sollen beim Umbau aussehen wie in nexnotes. Sollen dabei auch die Reiter
   durch die Seitenleiste mit Bereichen ersetzt werden (wie nexnotes und nexpaper), oder bekommen in diesem Schritt nur
   die Konto-Seiten (Profil, Sicherheit, Kontenliste, Anmelden) das neue Aussehen und der Rest folgt später?
   Vorschlag: jetzt nur die Konto-Seiten, die Seitenleiste als eigener Schritt.
2. **Beim Löschen eines Kontos die Zahl der Tagebuchseiten nennen?** Andere Apps sagen in der Rückfrage, wie viel
   verloren geht („34 Notizen“). nexdiary sagt heute nur „mit allem, was dazugehört“. Der Betreiber sieht nie, was
   geschrieben ist; eine Zahl wie „120 Seiten, 300 Fotos“ verriete nur die Menge. Soll sie dastehen?
   Vorschlag: ja, nur die Zahlen.
