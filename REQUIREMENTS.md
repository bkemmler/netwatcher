# Requirements: Netwatcher

Status: ⬜ offen, 🔧 implementiert, ✅ getestet. Angelegt 2026-12-19 (Umstellung auf uikit).
Bestehende Funktionen (Abschnitt 1) gelten als implementiert und durch die vorhandene Testsuite
abgedeckt; sie werden hier nur als Bezug für die neue Oberfläche geführt.
„✅ (Code)“ heißt: durch pytest/Smoke-Test geprüft, Sichtprüfung im Browser steht noch aus.

## 1 Bestand (alte Oberfläche, Flask)
- 🔧 R1.1 ARP-Scan, Detail-Scan (nmap), Scan-Profile, OPNsense/arpwatch/LibreNMS/Greenbone, Gotify, MQTT per CLI und Timer.
- 🔧 R1.2 REST-API `/api/v1/*` mit Token, `/healthz` ohne Anmeldung.
- ✅ R1.3 ~~Web-UI (Flask, Bootstrap)~~ entfernt 2026-12-19 (Entscheidung des Nutzers): Flask liefert nur noch API und healthz, alle anderen Pfade 404 (Test `test_old_pages_are_gone`).
- ✅ R1.4 ~~Keine Inline-Skripte in den Flask-Seiten~~ entfällt mit R1.3; Flask-CSP jetzt `default-src 'none'`.

## 2 Umstellung auf uikit (Web-Pilot)
- ✅ R2.1 uikit liegt geklont unter `.uikit` (nicht committet); genutzter Commit `bc41a68` steht im README (Check, pytest und Smoke-Test damit gelaufen); `.uikit/python` wird relativ zum Projektordner auf `sys.path` gesetzt. In `.uikit` wird nichts geändert.
- ✅ R2.2 Neue Oberfläche als eigener Prozess `python -m netwatcher ui`: Template `netwatcher/ui/netwatcher.ui.json`, Texte `i18n/de.json` und `i18n/en.json`, Logik in Python. `uikit_check` ok, alle Textschlüssel in DE/EN vorhanden.
- ✅ (Code) R2.3 Erreichbarkeit: uikit-Prozess im LAN mit **uikit-Login** (Benutzer in `ui-users.json` neben der DB, `0600`, scrypt) und **TLS** über `ui.crt`/`ui.key` neben der DB (selbstsigniert von `install.sh`). Ohne Benutzerdatei startet die UI nicht. Abmelden-Button, angemeldeter Name in der Kopfzeile. Bind-Adresse und Port konfigurierbar. Tests `test_add_user_*`, `test_tls_files_only_as_pair`, `test_serve_without_users_stops`, Smoke-Test Login/TLS/WebSocket. Alte bcrypt-Logins werden nicht übernommen.
- ✅ R2.4 Secrets (API-Token, Passwörter, Keys) kommen nie in den uikit-Zustand; Eingabefelder für Secrets bleiben leer, leer = behalten. Neues API-Token nur einmal als Toast. Tests `test_config_secrets_*`, `test_handlers`.
- ✅ R2.5 Ansicht Hersteller: Tabelle mit Anzahl Geräte, Suche, Sortierung; Doppelklick filtert die Geräteliste nach Hersteller. Auf watcher.lan im Browser abgenommen (2026-12-19, damals noch mit Hinweis-Toast statt Filter).
- ✅ (Code) R2.6 Ansicht Geräte: Statistik-Kacheln als Filter (Alle, Bekannt, Unbekannt, Offline, Neu 24h, doppelte IPs; zweiter Klick hebt auf; die Kachel des aktiven Filters ist markiert, ohne Filter „Alle“), Filter (Suche/CIDR, Hersteller mit Vorschlägen, Tag, Status), Spaltenwahl, seitenweise Tabelle mit Zeilen-Lieferant, Status- und Tag-Badges, Sortierung, Scan-Profil starten.
- ⬜ R2.6a Export CSV/JSON in der Oberfläche: vorerst aufgegeben (2026-12-19), wartet auf uikit-Download (Gap G7). JSON bis dahin über die REST-API.
- ✅ (Code) R2.7 Ansicht Gerätedetail (Reiter erst sichtbar, wenn ein Gerät geöffnet ist): Stammdaten, Metadaten bearbeiten (Name, Notizen, bekannt, Tags, Hostname übernehmen), DNS/OPNsense/Extern/OS/Dienste/HTTP/TLS/UPnP/SMB, Verlaufsdiagramm (Stufenlinie), Verlaufstabelle.
- ✅ (Code) R2.8 Ansicht Konfiguration: alle Felder und Aktionen der alten Seite (Gotify-Test, OPNsense-, Integrations- und MQTT-Sync, MQTT-Test, Token erzeugen, Verlauf bereinigen). Die Aktionen gegen echte Dienste sind nicht geprüft.
- ✅ (Code) R2.9 Benutzer anlegen in der Konfigurationsansicht und per `netwatcher add-user` (uikit-Login), min. 12 Zeichen, Name kleingeschrieben, bestehender Benutzer wird nicht überschrieben; Passwort bleibt nicht im Zustand. Neuer Benutzer kann sich ohne Neustart anmelden.
- ✅ (Code) R2.10 Jetzt scannen, Detail-Scan, Sprache DE/EN, Hell/Dunkel.
- ✅ (Code) R2.11 Meldungen als Toast statt Flash.
- 🔧 R2.12 Lücken des Frameworks stehen in `FRAMEWORK-GAPS.md`, nicht im Projekt nachgebaut.
- ✅ R2.13 Alte Oberfläche entfernt (Entscheidung des Nutzers 2026-12-19); Flask bleibt nur für API und healthz, bis uikit G7 und G14 schließt.
- ✅ R2.14 Tests für Handler und Zeilen-Lieferanten (`tests/test_ui.py`); README (Englisch) mit Start, Voraussetzung `.uikit`, genutztem Commit.
- 🔧 R2.16 Konfiguration nach Themen gegliedert (Scan, Integrationen, Benachrichtigungen, Web & API, Verlauf, Benutzer), großer Abstand je Thema, Speichern oben und unten, Benutzer getrennt mit Hinweis „sofort angelegt“. Buttons neben einem Feld (API-Token, Verlauf bereinigen, Benutzer anlegen) stehen in einer `row` mit `align: end` auf Höhe des Feldes und in natürlicher Breite. Rahmen je Thema fehlt im Framework (Gap G15). Browserprüfung offen.
- 🔧 R2.15 systemd-Unit `scripts/netwatcher-ui.service`, von `install.sh` (auch `--update`) installiert und gestartet. Auf dem Server nicht geprüft.
