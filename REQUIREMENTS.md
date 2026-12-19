# Requirements: Netwatcher

Status: ⬜ offen, 🔧 implementiert, ✅ getestet. Angelegt 2026-12-19 (Umstellung auf uikit).
Bestehende Funktionen (Abschnitt 1) gelten als implementiert und durch die vorhandene Testsuite
abgedeckt; sie werden hier nur als Bezug für die neue Oberfläche geführt.

## 1 Bestand (alte Oberfläche, Flask)
- 🔧 R1.1 ARP-Scan, Detail-Scan (nmap), Scan-Profile, OPNsense/arpwatch/LibreNMS/Greenbone, Gotify, MQTT per CLI und Timer.
- 🔧 R1.2 REST-API `/api/v1/*` mit Token, `/healthz` ohne Anmeldung.
- 🔧 R1.3 Web-UI (Flask, Bootstrap) mit Login, Geräte, Detail, Hersteller, Konfiguration.
- 🔧 R1.4 Keine Inline-Skripte (CSP `script-src 'self'`): Bearbeiten-Modus, Spaltenauswahl, Seitengröße und Verlaufsdiagramm über `static/*.js`. Test `tests/test_csp.py`; Browserprüfung offen.

## 2 Umstellung auf uikit (Web-Pilot)
- 🔧 R2.1 (Commit im README fehlt noch) uikit liegt geklont unter `.uikit` (nicht committet); genutzter Commit steht im README; `.uikit/python` wird relativ zum Projektordner auf `sys.path` gesetzt. In `.uikit` wird nichts geändert.
- ✅ R2.2 Neue Oberfläche als eigener Prozess `python -m netwatcher ui`: Template `netwatcher/ui/netwatcher.ui.json`, Texte `i18n/de.json` und `i18n/en.json`, Logik in Python.
- ✅ R2.3 Erreichbarkeit: uikit-Prozess im LAN **mit Zugriffstoken**; Zugang nur über den Flask-Login: Route `/ui` (nur angemeldet) leitet mit dem Token weiter. Token-Datei `0600` neben der DB, neuer Token bei jedem Start. Bind-Adresse und Port konfigurierbar (Entscheidung des Nutzers 2026-12-19). Grenzen: Abmelden widerruft den Token nicht, ein Token für alle, ohne TLS mitlesbar.
- ⬜ R2.4 Secrets (API-Token, Passwörter, Keys) kommen nie in den uikit-Zustand; Eingabefelder für Secrets bleiben leer, leer = behalten.
- 🔧 R2.5 Ansicht Hersteller: Tabelle mit Anzahl Geräte, Suche, Sortierung; Doppelklick filtert die Geräte nach Hersteller (vorerst Hinweis-Toast, bis R2.6 steht). Auf watcher.lan im Browser gesehen (2026-12-19): Tabelle, Sortierung, Toast, Englisch; Abnahme durch Nutzer offen.
- ⬜ R2.6 Ansicht Geräte: Statistik-Filter (Alle, Bekannt, Unbekannt, Offline, Neu 24h, doppelte IPs), Filter (Suche/CIDR, Hersteller, Tag, bekannt), seitenweise Tabelle mit Zeilen-Lieferant, Sortierung, Scan-Profil starten, Export CSV/JSON.
- ⬜ R2.7 Ansicht Gerätedetail: Stammdaten, Metadaten bearbeiten (Name, Notizen, bekannt, Tags, Hostname übernehmen), DNS/OPNsense/Extern/OS/Dienste/HTTP/TLS/UPnP/SMB, Verlaufsdiagramm, Verlaufstabelle.
- ⬜ R2.8 Ansicht Konfiguration: alle Felder und Aktionen der alten Seite (Tests, Syncs, Token erzeugen, Verlauf bereinigen).
- ⬜ R2.9 Benutzer anlegen bleibt in der neuen Konfigurationsansicht (für den Flask-Login).
- ⬜ R2.10 Jetzt scannen, Detail-Scan, Sprache DE/EN, dunkles Theme.
- ⬜ R2.11 Meldungen als Toast statt Flash.
- 🔧 R2.12 Lücken des Frameworks stehen in `FRAMEWORK-GAPS.md`, nicht im Projekt nachgebaut.
- 🔧 R2.13 Alte Oberfläche bleibt startbar, bis die neue vollständig ist und abgenommen wurde; Flask bleibt dauerhaft für Login, `/ui`, API, healthz und Export.
- ⬜ R2.14 Tests für Handler und Zeilen-Lieferanten; README (Englisch) mit Start, Voraussetzung `.uikit`, genutztem Commit.
- ⬜ R2.15 systemd-Unit für den neuen Prozess. (offen: bestätigen)
