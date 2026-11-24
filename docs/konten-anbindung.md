# Anbindung des Kontenmoduls (`nexkonten`) an nexdiary

Stand 24.11.2026, Zweig `konten` (ab `v0.12.0`, Schema 18). Vorbereitung, noch nichts angebunden. Maßgeblich sind der
Entwurf in nexlore (`Development/nexapps/Baupläne/Entwurf Konten, Einrichtung und Anmeldung.md`) und
`bauplaene/konten/SCHNITTSTELLE.md` (Zweig `konten`, 0.1.0). Vorbild für Aufbau und Oberfläche ist der Plan von
nexnotes (`nexnotes/docs/konten-anbindung.md`, Zweig `konten`). Was nexdiary braucht und die Schnittstelle nicht
hergibt: Abschnitt 12.

**Kurz:** Ein Umbenennen bricht in nexdiary nichts; alles hängt an `users.id`, auch die Verschlüsselung. Ein neues
Passwort (Link des Betreibers, Link per Mail) kostet keine Seite: die Datenschlüssel sind mit dem Hauptschlüssel
verpackt, nie mit dem Passwort (Test „Bestand“ prüft es). Das Eigene sind der **zweite Faktor als Pflicht**, eine
**E-Mail, die es nur halb gibt** (keine eigene Pflege, keine Bestätigung), „Passwort vergessen“, das **heute schon**
per Mail geht (24 Stunden, an bis zu fünf Konten einer Adresse), und die Regel, dass ein Anzeigename keinem fremden
Namen gleichen darf.

## 1. Bestand heute (0.12.0)

### Datenmodell (`backend/app/models.py`)

| Tabelle | Was zum Konto gehört |
|---|---|
| `users` (`:73-133`) | `id`; `name` String 64 `unique=True`, immer klein (`accounts.check_name`, `oidc_store.clean_name`), bei Einrichtung und Einladung vom Menschen eingegeben („Name“); `display_name` (80, leer: der Name wird gezeigt); `role`; `sign_in` (`password`/`oidc`); `password_hash`; `email` (255, kein Index, **kein `email_confirmed`, keine Herkunft**); `language`; `failed_logins`, `locked_until` (5 Fehlversuche, 15 min); `blocked_at`; **kein `deleted_at`**: Löschen ist endgültig, samt Datenschlüssel; `totp_*`; `avatar*`; `passkey_handle` (zufällig); `ai_allowed`, `immich_allowed` |
| `invites` (`:252-262`) | `token_hash`, `email`, `created_by`, `expires_at` (1, 7, 30 Tage); keine Rolle, kein Anzeigename, kein Name; eine offene je Adresse |
| `password_resets` (`:265-277`) | `token_hash`, `account_id`, `created_by` (NULL: selbst angefordert **oder** Befehl auf dem Server), `expires_at` |
| `auth_sessions` (`:147-171`) | `stage` (`full`/`setup`/`codes`, zweiter Faktor), `provider_checked` |
| `user_keys` (`:308-315`) | Datenschlüssel je Person, verpackt mit dem Hauptschlüssel (`keys/master.key`) |
| `api_tokens`, `passkeys`, `push_devices`, `oidc_links`, `shares` (Teilen einzelner Tage, `owner_id`/`to_user_id`), `capsules`, `immich_links`, `family_answers` | an der Konto-ID |

### Dienste und Router

| Ort | Was |
|---|---|
| `services/accounts.py` | `by_name` (`:46-47`), Anmelden **nur mit dem Namen** (`:164`), Blindhash, Sperre am Konto, bekannter Browser, eine Prüfung je Konto nacheinander; Einrichtungscode (`NEXDIARY_SETUP_TOKEN` über pydantic, `_setup_lock`); `accept_invite` übernimmt die Adresse der Einladung **ohne zu prüfen, ob ein anderes Konto sie hat** (`:255-256`) |
| `services/resets.py`, `routers/resets.py` | **Drei Wege schon heute:** selbst per Mail (`POST /api/auth/forgot`, `name` = Name oder Adresse, 24 h, über die Adresse **bis zu fünf Konten** `PER_MAIL`, keine Bestätigung nötig), Link des Betreibers (`POST /api/accounts/{id}/reset-link`, 24 h fest, per Mail oder angezeigt, nicht für gesperrte und nicht für sich selbst), **Befehl auf dem Server** `python -m app.reset_link <name>`. Einlösen beendet die Browser-Sitzungen und wartende Anmeldungen; der zweite Faktor bleibt |
| `services/vault.py` | Hauptschlüssel, Datenschlüssel je Person (AAD `nexdiary|user_keys|<id>`), Felder mit AAD `nexdiary|<id>|<tabelle>|<spalte>|<zeile>`; nichts aus Name oder Passwort |
| `services/totp.py`, `deps.py` | zweiter Faktor Pflicht für Passwort-Konten (`two_factor_required`, ab Werk an); Sitzungsstufen `setup` → `codes` → `full` (`deps.py:120-168`); Konten nur über Anbieter werden nie gezwungen |
| `routers/auth.py` | `GET/POST /api/setup` (`name`, `password`, `language`, `code`), `POST /api/auth/login` (`name` **höchstens 64**, `password`, `remember`; Bremse `addr:<ip>` je Absender), `PUT /api/me/profile` (nur `display_name`, darf keinem fremden Namen oder Anzeigenamen gleichen, `display_name_taken`), Betreiber: Liste, Löschen, Abmelden, Sperren/Entsperren, Rechte (KI, Immich), Rolle; `/accounts/{id}/totp/reset` |
| `routers/invites.py` | Betreiber `POST /api/invites` (`days`, `email`, `send`); `POST /api/invite/{token}` (`name`, `password`) |
| `deps.confirm_operator` (`:290-309`) | Betreiber ohne Passwort wird **gar nicht gefragt** |
| `security.end_all_sessions` (`:180-187`) | nur Browser-Sitzungen; API-Tokens, Passkeys, Push-Geräte und das Gerätecookie bleiben |
| `services/oidc_store.py` | Konten nur über Anbieter folgen der Adresse des Anbieters, nie auf eine, die ein anderes Konto hat (`:127-146`) |

### Wanderung

`PRAGMA user_version` mit eigenen Schritten (`db.py`, `MIGRATIONS`, Schema 18) unter `BEGIN IMMEDIATE`, Sicherung
davor, Aufzeichnung in `tests/schema/`, Probe gegen das alte Schema (`tests/migration_probe_v18.py`). Neue Spalten
kommen also als Schritt `_v19_…`, nicht über „fehlende Spalten ergänzen“.

### Frontend

`pages/AuthPages.tsx` (`SetupPage` Code, „Name“, Passwort; `LoginPage` „Name“ mit `autoComplete="username webauthn"`,
Passwort, „Angemeldet bleiben“, „Passwort vergessen?“, Passkey; `SecondFactorSetup`; `InvitePage` „Name“, Passwort;
`ForgotPage` „Name oder Mailadresse“; `ResetPage`), `pages/AccountPage.tsx` (Karte Profil: Anzeigename, darunter Name,
Rolle, E-Mail nur lesend), `pages/settings/ServerCards.tsx` (`AccountsCard`, `InviteDialog` mit Gültigkeit).
Bausteine: `AuthFrame`, `Primary`, `Problem`, `Or`, `Remember`, `Input`, `Card`, `Button`, `Feedback`,
`ProviderButtons`, `RecoveryCodes`/`KeepCodes`.

### iPhone-App

Gibt es noch nicht (nur eine Attrappe); entfällt.

## 2. Wo der Benutzername mehr ist als Anzeige

| Stelle | Rolle des Namens | Bewertung |
|---|---|---|
| `models.py:82` `unique`, immer klein | Eindeutigkeit | harmlos (wie nexnotes) |
| `services/accounts.py:46-47`, `:164` | Anmelden nur über den Namen | lösen (`resolve_login`, Adresse dazu) |
| `routers/auth.py:93-98` `LoginIn.name` `max_length=64`, ebenso Einrichtung und Einladung | Feldlänge | **lösen** (Lücke N2) |
| `routers/auth.py:511-527` `_taken_by_another` | Anzeigename ≠ fremder Name/Anzeigename | **lösen** (Lücke N1) |
| `services/resets.py:81-92` `accounts_for` | „Passwort vergessen“ per Name oder Adresse, bis zu fünf Konten | **lösen** (Regel 3: eine Adresse findet nur ein Konto, wenn sie bestätigt und eindeutig ist) |
| `reset_link.py:30-95` Befehl auf dem Server | sucht nach dem Namen | lösen: Hinweis, dass ein umbenanntes Konto den neuen Namen braucht; ohne Argument listet er die Namen |
| `routers/totp.py:104` `provisioning_uri`, `passkeys.py:235` `user_name` | Beschriftung im Authenticator bzw. Passkey | harmlos (Passkey-Anmeldung läuft über `passkey_handle`) |
| Logzeilen, Mailtexte, Antwortfelder (`auth.py:207`, `v1.py:60`, `resets.py:96`, `invites.py:131`) | Anzeige | harmlos |
| Teilen einzelner Tage (`shares`, `/api/shared/{owner}/{date}` mit der **ID**), Kapseln, Familienfrage, Immich, Web Push, Medien, Buch-PDF | an der ID | harmlos |
| **Verschlüsselung** (`vault.py:266-320`) | nichts aus Name oder Passwort | harmlos: Umbenennen und neues Passwort berühren keinen Schlüssel |

Ergebnis: **Ein Umbenennen bricht in nexdiary nichts.** Zu lösen sind die Feldlänge, die Regel für den Anzeigenamen,
„Passwort vergessen“ nach Regel 3 und die Adresse als Anmeldung.

## 3. Zuordnung nexdiary ↔ Modul

| Modul | nexdiary |
|---|---|
| `id` (`int`) | `users.id` |
| `username` | `users.name` (Feldname der Schnittstelle bleibt `name`) |
| `display_name` | `display_name` |
| `email` | `email` |
| `email_confirmed`, `email_source` | neu (Abschnitt 4) |
| `pending_email` | neue Tabelle `email_changes` |
| `has_password` | `sign_in == "password" and password_hash != ""` |
| `blocked` | `blocked_at is not None` |
| `operator` | `role == "operator"` |
| `picture` | `avatar_at` leer → `""`, sonst `avatar_source or "own"` |
| `Invite` | `invites`; `rights` = Zeile (keine Rolle: immer Mitglied); `display_name` neu |
| `Reset` | `password_resets` (vorhanden; `created_by` NULL heißt künftig nur „selbst angefordert“, der Befehl auf dem Server braucht eine Kennung, Lücke N10) |

Store `services/konten_store.py`. Besonderheiten:

| Store | nexdiary |
|---|---|
| `add_account` | **kein** Datenschlüssel nötig (entsteht beim ersten Bedarf, `vault.dek_for`) |
| `set_display_name` | vorher `_taken_by_another` (N1) |
| `set_email(source="provider")` | wie `oidc_store`: nie auf eine Adresse, die ein anderes Konto hat |
| `end_sessions` | `end_all_sessions` **und** `totp.forget_account` (wartende Anmeldungen mit zweitem Faktor) |
| `set_password` | wie `resets.use`: Hash, `sign_in = password`, Sperre weg; **Datenschlüssel bleibt** |
| nach `setup`, `accept_invite`, `use_reset` | die App startet die Sitzung selbst (`auth.start`) mit der Stufe `setup`, solange der Faktor fehlt (Lücke N11) |

`nexkonten.configure(AppConfig(app_name="nexdiary", setup_token=lambda: get_settings().setup_token,
logger_name="nexdiary.auth"))`; der Einrichtungscode und `_setup_lock` (zwei Betreiber zugleich) bleiben erhalten.

## 4. Neue Spalten und Wanderung (Schritt `_v19_…`)

| Neu | Vorgabe | Bedeutung |
|---|---|---|
| `users.email_confirmed` | `1` für jede vorhandene Adresse, danach `0` für Adressen, die nur dem Anbieter folgen (`sign_in = 'oidc'`) | Regel 2; Adressen aus Einladungen hat der Betreiber eingetippt, sie gelten heute für Reset-Mails |
| `users.email_source` | `''`, für `sign_in = 'oidc'` mit Adresse `'provider'` | Herkunft (heute nicht gespeichert, aus dem Anmeldeweg ableitbar) |
| `users.avatar_source` | `''` | vorhandene Bilder sind eigene |
| `invites.display_name` | `''` | |
| Tabelle `email_changes` | leer | wartende Adresse |
| Index auf `lower(email)` | nicht eindeutig | Doppel gibt es (Fixture `kim`/`lou`: zwei Einladungen genügen) |

Mit Aufzeichnung `tests/schema/v19.sql` und einer Probe gegen Schema 18 wie `migration_probe_v18.py`. Rückweg auf 0.12
nur über die Sicherung vor dem Schritt (wie bei jedem Schema-Schritt in nexdiary).

## 5. Routen

| Route | Heute | Künftig |
|---|---|---|
| `POST /api/setup` | `name`, `password`, `language`, `code` | dazu `display_name` (Pflicht laut Entwurf, Frage 3), `email`, `password_confirm` |
| `POST /api/auth/login` | `name` (64), `password`, `remember` | `name` auf 254; `resolve_login`; Sperre, bekannter Browser, Passkey bleiben App-Sache |
| `POST /api/auth/forgot` | Name oder Adresse, 24 h, bis zu 5 Konten | `forgot`: 1 h, nur bestätigte eindeutige Adressen, per Name an die eigene Adresse auch bei Doppel |
| `POST /api/accounts/{id}/reset-link` | 24 h | `reset_link` (24 h, gleich) |
| `PUT /api/me/profile` | `display_name` | dazu `name`, `email`, `password` |
| neu `GET/POST /api/email/{token}`, `DELETE /api/me/pending-email` | – | Bestätigungslink |
| `POST /api/invites` | `days`, `email`, `send` | dazu `display_name` |
| `POST /api/invite/{token}` | `name`, `password` | dazu `display_name`, `email`, `password_confirm` (das Formular von 0.12.0 geht weiter) |
| neu `PUT /api/accounts/{id}/name`, `…/display-name`, `DELETE /api/accounts/{id}/email` | – | Betreiber |

## 6. Oberfläche

Vorbild nexnotes, nur vorhandene Bausteine (`AuthFrame`, `Primary`, `Problem`, `Or`, `Remember`, `Input`, `Card`,
`Button`, `Feedback`, `ProviderButtons`, Dialog der Kontenliste). Kein neuer Baustein.

| Bildschirm | Heute | Künftig | Sichtbar anders |
|---|---|---|---|
| **Ersteinrichtung** | Code, „Name“, Passwort | Code, Anzeigename, **Benutzername**, **E-Mail**, Passwort, **Passwort wiederholen**, Sprache; danach zweiter Faktor wie heute | vier Felder mehr |
| **Anmelden** | „Name“ (`username webauthn`), Passwort, Angemeldet bleiben, Passwort vergessen?, Passkey | „Benutzername oder E-Mail“ (`autoComplete` bleibt `username webauthn`), sonst gleich | Beschriftung |
| **Passwort vergessen** | „Name oder Mailadresse“ | „Benutzername oder E-Mail“; Antwort `account.forgotSent` | Wortlaut |
| **Neues Passwort** | Passwort zweimal, Satz mit Name, „Dein zweiter Faktor bleibt.“ | gleich, Satz nennt den Benutzernamen | nichts |
| **Einladung annehmen** | „Name“, Passwort | Anzeigename, **Benutzername**, **E-Mail**, Passwort zweimal; Anbieter | drei Felder mehr |
| **Profil** | Anzeigename; Name, Rolle, E-Mail nur lesend | Anzeigename, **Benutzername**, **E-Mail** als Felder (wartend mit „Zurücknehmen“), Passwortdialog beim Ändern | Name und E-Mail werden Felder |
| **Konten** | `display_name || name`, Name klein; Menü mit Reset-Link | darunter „Benutzername · E-Mail“, Hinweis doppelte Adresse; Menü dazu Benutzername/Anzeigename ändern, Adresse entfernen; Einladen dazu Anzeigename | neue Menüpunkte |

## 7. Passwort vergessen

nexdiary hat beide Wege schon. Was sich ändert: Link per Mail **1 Stunde statt 24**, eine Adresse erreicht **nur noch
ein Konto** (bestätigt und eindeutig; heute bis zu fünf), per Name geht der Link weiter an die eigene Adresse. Der
Befehl auf dem Server bleibt (Lücke N10). Der zweite Faktor bleibt bei jedem Weg; die Datenschlüssel bleiben
(geprüft).

## 8. Test „Bestand“

`backend/tests/test_bestand.py` mit `backend/tests/bestand/bestand-0.12.0.sql.gz` (gebaut von 0.12.0 mit
`tests/bestand/bauen.py`, Beschreibung in `bestand-0.12.0.json`; der Hauptschlüssel folgt aus `fixture_key()` wie in
`fixtures/v17`, kein Schlüssel im Repo; `PRAGMA user_version` steht im JSON, weil ein SQL-Abzug es nicht trägt). Der
Test legt den Schlüssel der Fixture an die Stelle des Testlaufs und danach den alten zurück. Start:

    cd backend && .venv/Scripts/python -m pytest tests/test_bestand.py -q

Konten (alle Passwort-Konten mit zweitem Faktor, wie der Betreiber es ab Werk verlangt): `betrieb` (Einrichtung mit
Code, eine Seite), `jonas` (Adresse aus der Einladung, zwei Seiten, eine mit Erika geteilt, API-Token, offener Link
per Mail), `erika-muster` (ohne Adresse, eine Seite, offene Sitzung, offener Link des Betreibers), `kim`/`lou`
(dieselbe Adresse aus zwei Einladungen), `robin.sso` (nur Anbieter, eine Seite), `gesperrt` (vom Betreiber), offene
Einladung (30 Tage).

Geprüft (25 grün): Start ergänzt nur (Schema gleich oder höher); Konten wie vorher; Anmelden mit Name (auch groß),
Passwort und Code; Wiederherstellungscode; falsches Passwort und Gesperrte bleiben draußen; Anbieter; Sitzung;
API-Token; **jede versiegelte Seite öffnet sich**; der **geteilte Tag** öffnet sich für Erika; **Link des Betreibers
und Link per Mail geben ein neues Passwort, und die Seiten (auch der geteilte Tag) bleiben lesbar**; offene Einladung
mit dem Formular von 0.12.0; „Passwort vergessen“ mit eindeutiger Adresse und per Name auch bei doppelter Adresse;
doppelte Adresse meldet niemanden an.

Strikte `xfail` (3): Anmelden mit eindeutiger Adresse; eine doppelte Adresse bekommt **keinen** Link mehr (heute geht
er an beide); ein umbenanntes Konto behält sein Tagebuch und seine Freigaben.

Gegen neun Mutationen geprüft, jede Rückgabecode 1 (Skript im Scratchpad `mut_nexdiary.py`):

| Mutation | rot in |
|---|---|
| Name mit Groß/Klein verglichen | Anmelden groß |
| ein Rücksetzen wirft den Datenschlüssel weg | Seiten nach Link des Betreibers und per Mail |
| Start beendet Sitzungen / löscht Freigaben / löscht offene Links / löscht API-Tokens | Start ergänzt nur und die jeweiligen Wege |
| Gesperrte kommen herein | Gesperrte bleiben draußen |
| „Passwort vergessen“ nur per Name | eindeutige Adresse |
| Regel 3 vorab gebaut | das strikte `xfail` wird rot, wie es soll |

Vor dem Aufspielen dieselbe Probe auf einer **Kopie** der Live-Datenbank mit ihrem Hauptschlüssel (Regel 11):
doppelte Adressen zählen (`SELECT lower(email), count(*) FROM users WHERE email <> '' GROUP BY 1 HAVING count(*) > 1`).
Bei nexdiary wahrscheinlich, weil Einladungen Adressen nie gegen andere Konten prüfen.

## 9. Risiken

1. **Doppelte Adressen** entstehen heute leicht (zwei Einladungen); nach dem Umbau findet eine solche Adresse kein
   Konto mehr, beim Anmelden nicht und bei „Passwort vergessen“ nicht. Wer bisher den Link per Adresse bekam, muss den
   Namen nehmen.
2. **Link per Mail nur noch eine Stunde** (heute 24): sichtbare Änderung, in den Hinweis zur Fassung.
3. **Zweiter Faktor**: Das Modul legt Konten an, die Sitzung macht die App; vergisst eine Route `auth.start`, käme ein
   Konto ohne Faktor in die volle Sitzung. Test je Weg (Einrichtung, Einladung, Reset).
4. **Hauptschlüssel**: Der Test „Bestand“ auf der Kopie braucht den echten Schlüssel der Instanz; er gehört nie in
   eine Datei des Repos.
5. Wie nexnotes: Bremse am Konto, Feldlänge, Fehlerkennungen, Mailtexte.

## 10. Offene Fragen

1. „Passwort vergessen“: 1 Stunde wie überall, oder bleibt nexdiary bei 24?
2. Befehl auf dem Server (`reset_link`): bleibt er? Dann braucht das Modul einen Weg ohne Handelnden (N10).
3. Einrichtung: Anzeigename Pflicht (Entwurf), heute gibt es ihn dort gar nicht.
4. Wie nexnotes: Betreiber nur über Anbieter (heute ohne jede Nachfrage), Gültigkeit 1/7/30 Tage für Einladungen.
5. Sollen API-Tokens, Passkeys und Push-Geräte bei einem neuen Passwort enden (heute nein)?

## 11. Reihenfolge beim Bau

1. `nexkonten` und `nexoidc` 1.1.0 per `sync.py`, Vertragstests grün.
2. Schema-Schritt 19 mit Aufzeichnung und Probe; `services/konten_store.py`.
3. Login, Einrichtung, Einladung, „Passwort vergessen“ und Link über das Modul, je mit Sitzungsstufe des zweiten
   Faktors; `xfail` für Adresse und Regel 3 weg.
4. Profil (Benutzername, Adresse mit Bestätigung), Betreiberaktionen; letztes `xfail` weg.
5. Oberfläche nach Abschnitt 6 zeigen und abnehmen lassen.

## 12. Passt das Modul?

Lücken der Vorlagen, geprüft für nexdiary:

| | nexdiary |
|---|---|
| L1 Betreiber ohne Passwort | **betroffen, stärker**: `confirm_operator` fragt ihn gar nicht |
| L2 Sperre und Fehlversuche am Konto, bekannter Browser, eine Prüfung je Konto | **betroffen** (5 Fehlversuche) |
| L3 Gültigkeit 1/7/30 | **betroffen** für Einladungen; Reset-Link schon 24 h fest |
| L5 gelöschte Konten belegen ihren Namen | **nicht betroffen**: endgültiges Löschen, Name sofort frei, nichts hängt am Namen |
| L6 „bestätigt“ und „Herkunft“ unabhängig | betroffen, aber einfach: beide Spalten neu |
| L7 was `end_sessions` beendet | **betroffen**: nur Browser heute; API-Tokens, Passkeys, Push bleiben; wartende 2FA-Anmeldungen müssen mit weg |
| L8 alte Namen als Alias | **nicht betroffen** |
| R7 Einrichtungscode aus `.env` | betroffen |
| R10 Fehlerkennungen | betroffen (`invalid_account_name`, `name_taken`, `invalid_email`, `display_name_taken`, `display_name_invalid`) |

Neu oder hier bestätigt:

| | Was nexdiary braucht | Was die Schnittstelle hergibt | Vorschlag |
|---|---|---|---|
| **N1** | Anzeigename ≠ fremder Benutzername/Anzeigename (NFKC, ohne Groß/Klein), Fehler `display_name_taken`; umgekehrt auch beim Benutzernamen; **wie nexlore** | keine Eindeutigkeit, kein Code | Store-Haken `display_name_taken(name, except_id)`, Code `display_name_taken` |
| **N2** | Anmeldefeld 254 Zeichen (heute 64); `autoComplete="username webauthn"` muss bleiben dürfen | nichts zur Länge; `SCREENS` nennt `autocomplete="username"` | Länge in den Vertrag; `autoComplete` darf ein App-Zusatz (`webauthn`) ergänzen |
| **N10** | **Link ohne Handelnden** (Befehl auf dem Server, wenn der einzige Betreiber sein Passwort vergaß); heute `created_by` NULL wie „selbst angefordert“ | `reset_link` verlangt `actor_id` und Passwort; `forgot` nur mit Mailserver | Funktion `server_reset_link(store, account_id)` mit eigener Kennung im Reset (`created_by` = Kennung „Server“), oder im Vertrag erlauben, dass die App `store.start_reset` direkt ruft |
| **N11** | Nach Einrichtung, Einladung und Reset kommt die **Pflicht zum zweiten Faktor** (Sitzungsstufe `setup`) | Modul liefert nur `Account` | im Vertrag festhalten: die Sitzung startet die App, auch die Stufe; Pflichttest je Weg |
| **N12** | „Passwort vergessen“ ist heute 24 h | 1 h fest | Entscheidung (Frage 1); falls je App, Parameter wie bei L3 |
| **R13** | Datenschlüssel bei `add_account` | nicht nötig (entsteht beim ersten Bedarf) | keine Lücke; geprüft |
| **R14** | Ohne Passwort-Anmeldung darf nur der Betreiber einlösen und anmelden | `password_login` als Parameter | App übergibt für den Betreiber `True` |
