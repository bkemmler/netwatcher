# Requirements: Netwatcher

Status: ⬜ offen, 🔧 implementiert, ✅ getestet. Angelegt 2026-12-19 (Umstellung auf uikit).
Bestehende Funktionen (Abschnitt 1) gelten als implementiert und durch die vorhandene Testsuite
abgedeckt; sie werden hier nur als Bezug für die neue Oberfläche geführt.
„✅ (Code)“ heißt: durch pytest/Smoke-Test geprüft, Sichtprüfung im Browser steht noch aus.

## 1 Bestand (früher Flask)
- 🔧 R1.1 ARP-Scan, Detail-Scan (nmap), Scan-Profile, OPNsense/arpwatch/LibreNMS/Greenbone, Gotify, MQTT per CLI und Timer.
- ✅ R1.2 REST-API `/api/v1/*` mit Token (nur Header, Vergleich in konstanter Zeit), `/healthz` ohne Anmeldung. Seit v1.11.0 als uikit-Routen im UI-Prozess (Port 5001, HTTPS); Pfade `/api/v1/device?id=`, `/api/v1/history?device_id=` (Gap G16). Test `test_http_routes`, Smoke-Test.
- ✅ R1.3 ~~Web-UI (Flask, Bootstrap)~~ entfernt 2026-12-19 (Entscheidung des Nutzers).
- ✅ R1.4 ~~Keine Inline-Skripte in den Flask-Seiten~~ entfällt mit R1.3.
- ✅ (Code) R1.5 Flask, gunicorn, `netwatcher-web.service`, `restart-web.sh`, `recover-web.sh` und Port 5000 entfernt (v1.11.0); `install.sh --update` entfernt den alten Dienst. pytest grün, auf dem Server nicht geprüft.

## 2 Umstellung auf uikit (Web-Pilot)
- ✅ R2.1 uikit liegt geklont unter `.uikit` (nicht committet); genutzter Commit `0aa22df` steht im README (Check, pytest und Smoke-Test damit gelaufen); `.uikit/python` wird relativ zum Projektordner auf `sys.path` gesetzt. In `.uikit` wird nichts geändert.
- ✅ R2.2 Neue Oberfläche als eigener Prozess `python -m netwatcher ui`: Template `netwatcher/ui/netwatcher.ui.json`, Texte `i18n/de.json` und `i18n/en.json`, Logik in Python. `uikit_check` ok, alle Textschlüssel in DE/EN vorhanden.
- ✅ (Code) R2.3 Erreichbarkeit: uikit-Prozess im LAN mit **uikit-Login** (Benutzer in `ui-users.json` neben der DB, `0600`, scrypt) und **TLS** über `ui.crt`/`ui.key` neben der DB (selbstsigniert von `install.sh`). Ohne Benutzerdatei startet die UI nicht. Abmelden-Button, angemeldeter Name in der Kopfzeile. Bind-Adresse und Port konfigurierbar. Tests `test_add_user_*`, `test_tls_files_only_as_pair`, `test_serve_without_users_stops`, Smoke-Test Login/TLS/WebSocket. Alte bcrypt-Logins werden nicht übernommen.
- ✅ R2.4 Secrets (API-Token, Passwörter, Keys) kommen nie in den uikit-Zustand: uikit-Geheimfelder (`secret: true`), Wert nur mit Speichern/Benutzer anlegen in `data.secrets`, leer = behalten. Neues API-Token nur einmal als Toast. Tests `test_config_secrets_*`, `test_handlers`.
- ✅ R2.5 Ansicht Hersteller: Tabelle mit Anzahl Geräte, Suche, Sortierung; Doppelklick filtert die Geräteliste nach Hersteller. Auf watcher.lan im Browser abgenommen (2026-12-19, damals noch mit Hinweis-Toast statt Filter).
- ✅ (Code) R2.6 Ansicht Geräte: Statistik-Kacheln als Filter (Alle, Bekannt, Unbekannt, Offline, Neu 24h, doppelte IPs; zweiter Klick hebt auf; die Kachel des aktiven Filters ist markiert, ohne Filter „Alle“), Filter (Suche/CIDR, Hersteller mit Vorschlägen, Tag, Status), Spaltenwahl, seitenweise Tabelle mit Zeilen-Lieferant, Status- und Tag-Badges, Sortierung, Scan-Profil starten.
- ✅ (Code) R2.6a Export CSV/JSON in der Oberfläche: Buttons in der Filterzeile, alle Geräte des aktuellen Filters in aktueller Sortierung über `app.download` (Gap G7 geschlossen). Test `test_handlers`, Smoke-Test Download.
- ✅ (Code) R2.6b Statistik-Kacheln farbig wie früher: Bekannt grün, Unbekannt gelb, Offline rot und Doppelte IPs gelb (beide nur bei > 0), Neu blau, Alle neutral; Rahmen und Zahl farbig, aktive Kachel in eigener Farbe hinterlegt. uikit `variant` an `stat` (G17 geschlossen, v1.12.0), Offline/Doppelte über `{dev.tone.*}` aus Python. Test `test_handlers`; im Browser nicht angesehen.
- ✅ (Code) R2.7 Ansicht Gerätedetail (Reiter erst sichtbar, wenn ein Gerät geöffnet ist): Stammdaten, Metadaten bearbeiten (Name, Notizen, bekannt, Tags, Hostname übernehmen), DNS/OPNsense/Extern/OS/Dienste/HTTP/TLS/UPnP/SMB, Verlaufsdiagramm (Stufenlinie), Verlaufstabelle.
- ✅ (Code) R2.8 Ansicht Konfiguration: alle Felder und Aktionen der alten Seite (Gotify-Test, OPNsense-, Integrations- und MQTT-Sync, MQTT-Test, Token erzeugen, Verlauf bereinigen). Die Aktionen gegen echte Dienste sind nicht geprüft.
- ✅ (Code) R2.9 Benutzer anlegen in der Konfigurationsansicht und per `netwatcher add-user` (uikit-Login), min. 12 Zeichen, Name kleingeschrieben, bestehender Benutzer wird nicht überschrieben; Passwort bleibt nicht im Zustand. Neuer Benutzer kann sich ohne Neustart anmelden.
- ✅ (Code) R2.10 Jetzt scannen, Detail-Scan, Sprache DE/EN, Hell/Dunkel.
  Seit uikit `f8aaf29` gilt der Sprachwechsel je Nutzer: Netwatcher merkt ihn in `me.view.lang` (bis v1.13.0 `me.lang`) und formatiert Zellen, Detail und Toasts danach (v1.12.0, Test `test_handlers` mit simuliertem Nutzer). Seit v1.13.0 (R2.17) ist das Detail je Nutzer; Grenze nur noch: „Alle“ in der gemeinsamen Tag-Liste bleibt in der Startsprache. Tabellen-Neuladen und Toasts gehen nur an den Auslöser (uikit R5.15, hingenommen).
- ✅ (Code) R2.11 Meldungen als Toast statt Flash.
- 🔧 R2.12 Lücken des Frameworks stehen in `FRAMEWORK-GAPS.md`, nicht im Projekt nachgebaut.
- ✅ R2.13 Alte Oberfläche entfernt (Entscheidung des Nutzers 2026-12-19); seit v1.11.0 auch Flask selbst (R1.5).
- ✅ R2.14 Tests für Handler und Zeilen-Lieferanten (`tests/test_ui.py`); README (Englisch) mit Start, Voraussetzung `.uikit`, genutztem Commit.
- 🔧 R2.16 Konfiguration nach Themen gegliedert (Scan, Integrationen, Benachrichtigungen, Web & API, Verlauf, Benutzer), jedes Thema eine Karte mit Rahmen und Titel (`column` `title`, Gap G15 geschlossen), großer Abstand je Thema, Speichern oben und unten, Benutzer getrennt mit Hinweis „sofort angelegt“. Buttons neben einem Feld (API-Token, Verlauf bereinigen, Benutzer anlegen) stehen in einer `row` mit `align: end` auf Höhe des Feldes und in natürlicher Breite. Browserprüfung offen.
- ✅ (Code) R2.17 Zustand je Nutzer (G2, uikit `me.`, v1.13.0): Tab, Suche, Filter, Hersteller, Tag, Sortierung, Spalten, Auswahl, Scan-Profil, Geräte-Detail (`me.det.*`) und Benutzerformular liegen unter `me.*`; Kacheln, Hersteller-/Tag-Liste, Remote-Schalter und Konfiguration bleiben gemeinsam. Gespeichert wird seit v1.14.0 nur `me.view` (R2.22), für den Rest gelten nach Neustart die Standardwerte. Hingenommen: offenes Detail eines anderen Nutzers bleibt bis zum erneuten Öffnen alt. Test `test_handlers` mit zwei Nutzern, Smoke-Test; im Browser nicht geprüft.
- ✅ R2.18 Scan mit Fortschritt (v1.14.0): ARP-, Detail- und Profil-Scan aus der Oberfläche zeigen in einer Zeile unter der Werkzeugleiste für alle Nutzer Balken, Stand („2 / 5 · IP“), Ergebnis oder Fehlermeldung; ARP nur „läuft“. Geräteliste und Kacheln aktualisieren sich danach selbst; abgeschalteter Detail-Scan und „kein Gerät fällig“ werden gemeldet. pytest, im Browser mit simulierten Scans; echte Scans auf dem Server vom Nutzer bestätigt (2026-12-22).
- ✅ R2.19 Ein Scan zur Zeit, Geräte-Scans abbrechbar (v1.14.0): zweiter Start wird mit Hinweis abgelehnt, Abbrechen wirkt nach dem laufenden Gerät, ARP-Scan nicht stoppbar, Timer-Scans unverändert. pytest, im Browser mit simulierten Scans.
- ✅ R2.20 In der Geräteliste bearbeiten (v1.14.0): Name, Notizen (Text) und Spalte „Bekannt“ (Checkbox), sofort gespeichert; Tags bleiben in der Detailansicht. pytest; im Browser Name und „Bekannt“ geprüft.
- ✅ R2.21 IPv4-Zelle öffnet mit einem Klick die Detailansicht, Doppelklick bleibt (v1.14.0). Klick im Browser geprüft.
- ✅ R2.22 Ansicht dauerhaft je Nutzer (v1.14.0): Spaltenbreiten, Sortierung, ausgeblendete Spalten und Sprache in `ui-view.json` neben der DB; Menü „Ansicht zurücksetzen“ (Sprache bleibt). Suche, Filter und geöffnetes Gerät werden nicht gespeichert. pytest, im Browser über einen Neustart geprüft.
- ✅ R2.23 CSV-Export gegen Formeln abgesichert (v1.14.0): `'` vor Werten, die mit `=`, `+`, `-` oder `@` beginnen; JSON unverändert. pytest.
- ✅ R2.15 systemd-Unit `scripts/netwatcher-ui.service`, von `install.sh` (auch `--update`) installiert und gestartet. Update auf v1.14.0 auf dem Server vom Nutzer bestätigt (2026-12-22).
