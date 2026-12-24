# Netwatcher (v1.15.0)

Netzwerk-Geräte-Scanner für den Einsatz in einem Proxmox-LXC (Debian 13 / Trixie).
Scanned alle 5 Minuten das lokale Netzwerk nach neuen Geräten (`arp-scan`),
führt alle 6 Stunden Detail-Scans (`nmap -O -sV`) durch, synchronisiert
stündlich OPNsense-Dnsmasq-Daten (konfigurierbar) und alle 15 Minuten die lokale
arpwatch-Datei. Alles wird in SQLite gespeichert und in einer Web-UI mit
Suche/Filter sowie Konfiguration dargestellt, dazu eine REST-API. Neue, offline oder
port-veränderte Geräte lösen eine Gotify-Benachrichtigung aus; alle Geräte
können per MQTT an Home Assistant publiziert werden.

Sprache: Deutsch (englische Version: [README.md](README.md)) — UI unterstützt DE/EN mit Browser-Auto-Erkennung und Cookie-Persistenz (Wechsel über Navbar).

## Voraussetzungen (im LXC)

- Debian 13 (Trixie) – Python 3.12+
- `arp-scan`, `nmap`, `arpwatch`, `sudo` (Container braucht `CAP_NET_RAW`)
- `python3-venv`

> LXC muss `CAP_NET_RAW` erlaubt haben, sonst kann `arp-scan` keine Layer-2-
> Pakete senden. In der Proxmox-Konfiguration des Containers (`/etc/pve/lxc/CTID.conf`)
> sicherstellen, dass kein `lxc.cap.drop` `net_raw` enthält. Unprivileged
> Container benötigen zusätzlich `/dev/net/just_network_access` – meist
> reicht `CAP_NET_RAW` bis `25` verfügbar.

## Installation (automatisch)

Der Installer `scripts/install.sh` führt alle Schritte automatisiert aus:

```sh
# als root im LXC
bash scripts/install.sh
```

Der Installer fragt interaktiv nach:
- System-User (Default: `netwatcher`)
- Verzeichnisse (Default: `/opt/netwatcher`)
- Admin-Benutzername und Passwort (min. 12 Zeichen)

Anschließend sind alle systemd-Units aktiv und die Web-UI erreichbar.
Jeder `install.sh`- / `install.sh --update`-Lauf zieht außerdem fehlende
Python-Dependencies nach (`pip install --upgrade -r requirements.txt`).

**Non-interaktive Installation** (CI/Automatisierung):

```sh
INTERACTIVE=0 bash scripts/install.sh
```

**Nach einem Code-Update nur Units + Web-UI aktualisieren:**

```sh
bash scripts/install.sh --update
```

Seit v1.11.0 gibt es keinen Flask/gunicorn-Dienst mehr: `--update` stoppt und entfernt den alten
`netwatcher-web.service` (Port 5000). REST-API und `/healthz` liefert die Web-UI auf Port 5001
(HTTPS), siehe [REST API](#rest-api).

**De-Installation:**

```sh
bash scripts/install.sh --uninstall
```

## Manuelle Installation

```sh
# als root im LXC
apt update
apt install -y python3-venv python3-pip arp-scan nmap arpwatch sudo

useradd --system --create-home --home-dir /opt/netwatcher netwatcher
sudo -u netwatcher git clone <repo-url> /opt/netwatcher/app

sudo -u netwatcher bash -lc '
  cd /opt/netwatcher/app
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
'

export NETWATCHER_DB=/opt/netwatcher/data/netwatcher.db
install -d -m 750 -o netwatcher -g netwatcher /opt/netwatcher/data

sudo -u netwatcher bash -lc "
  export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  set -a; source /etc/default/netwatcher 2>/dev/null; set +a
  export NETWATCHER_DB=$NETWATCHER_DB
  cd /opt/netwatcher/app
  .venv/bin/python -m netwatcher init-db
  .venv/bin/python -m netwatcher add-user admin  # fragt Passwort ab (min. 12)
"
chmod 640 /opt/netwatcher/data/netwatcher.db
chown netwatcher:netwatcher /opt/netwatcher/data/netwatcher.db
```

Nicht-interaktives Anlegen ohne Passwort in der Prozessliste:

```sh
printf '%s' 'geheimes-passwort' > /tmp/pw && chmod 600 /tmp/pw
.venv/bin/python -m netwatcher add-user admin --password-file /tmp/pw
rm -f /tmp/pw
```

## systemd-Units (manuell)

Die Templates in `scripts/` enthalten Platzhalter (`__NETWATCHER_USER__` etc.).
Der `install.sh`-Installer befüllt diese automatisch. Für manuelle Installation:

| Platzhalter | Beispiel |
|---|---|
| `__NETWATCHER_USER__` | `netwatcher` |
| `__NETWATCHER_DIR__` | `/opt/netwatcher/app` |
| `__NETWATCHER_DB__` | `/opt/netwatcher/data/netwatcher.db` |
| `__NETWATCHER_DB_DIR__` | `/opt/netwatcher/data` |
| `__NETWATCHER_BIN__` | `/opt/netwatcher/app/.venv/bin/python -m netwatcher` |
| `__NETWATCHER_REMOTE_INTEGRATIONS__` | `0` |

| Timer | Rhythmus | Job |
|---|---|---|
| `netwatcher-scan.timer` | alle 5 Min | `scan` (arp-Erkennung) |
| `netwatcher-detail.timer` | alle 6 Std | `detail-scan` (nmap) |
| `netwatcher-opnsense.timer` | jede Std | `opnsense-sync` (zusätzlich gedrosselt via `opnsense_interval_hours`) |
| `netwatcher-arpwatch.timer` | alle 15 Min (fix) | `arpwatch-sync` (lokale Datei, kein Intervall-Config) |
| `netwatcher-history-cleanup.timer` | täglich 03:15 | `cleanup-history` (Retention, Default 30 Tage) |

```sh
# Platzhalter via sed ersetzen (Beispiel: SERVICEFILE ersetzen)
SUD_BIN="/opt/netwatcher/app/.venv/bin/python -m netwatcher"
for f in scripts/netwatcher-*.service; do
  sed -e "s|__NETWATCHER_USER__|netwatcher|g" \
      -e "s|__NETWATCHER_DIR__|/opt/netwatcher/app|g" \
      -e "s|__NETWATCHER_DB__|/opt/netwatcher/data/netwatcher.db|g" \
      -e "s|__NETWATCHER_DB_DIR__|/opt/netwatcher/data|g" \
      -e "s|__NETWATCHER_BIN__|$SUD_BIN|g" \
      -e "s|__NETWATCHER_REMOTE_INTEGRATIONS__|0|g" \
      $f > /etc/systemd/system/$(basename $f)
done

cp scripts/netwatcher-*.timer /etc/systemd/system/

systemctl daemon-reload
mkdir -p /opt/netwatcher/data
chown -R netwatcher:netwatcher /opt/netwatcher/data
systemctl enable --now netwatcher-ui.service
systemctl enable --now netwatcher-scan.timer
systemctl enable --now netwatcher-detail.timer
systemctl enable --now netwatcher-opnsense.timer
systemctl enable --now netwatcher-arpwatch.timer
systemctl enable --now netwatcher-history-cleanup.timer
```

Scan/Detail-Units laufen als `root` (brauchen `CAP_NET_RAW`) mit `flock`-Schutz
gegen Überlappung; OPNsense/arpwatch/Cleanup laufen als `netwatcher`-User.
Timer nutzen `RandomizedDelaySec` gegen Boot-Kollisionen.

## Bedienung

- **Web-UI**: `https://<lxc-ip>:5001/` (uikit, siehe unten). Selbstsigniertes Zertifikat einmal im Browser bestätigen.
- Login mit Benutzer aus `add-user` oder *Konfiguration*; „Abmelden“ in der Werkzeugleiste
- Sprache: Die `language`-Config ist die Startsprache (gilt auch für Gotify/MQTT-Meldungen); der Wechsel DE/EN in der Oberfläche gilt nur für den angemeldeten Nutzer und bleibt gemerkt. Grenze: Nur der Eintrag „Alle“ im Tag-Filter bleibt in der Startsprache
- Mehrere Nutzer gleichzeitig: Suche, Filter, Sortierung, Spalten, offener Tab und Geräte-Detail gelten je Nutzer. Spaltenbreiten, Sortierung, ausgeblendete Spalten und Sprache überstehen einen Neustart (`ui-view.json` neben der DB); Suche, Filter und geöffnetes Gerät nicht. *Ansicht → Ansicht zurücksetzen* stellt Spalten, Breiten und Sortierung auf Standard, die Sprache bleibt. Speichern lädt die Gerätetabelle und zeigt die Meldung nur beim Auslöser; die Kacheln aktualisieren sich bei allen, neue Zeilen sehen andere beim nächsten Klick oder Filter. Hat ein anderer Nutzer dasselbe Gerät im Detail offen, sieht er die alten Werte bis zum erneuten Öffnen
- Kachelfarben: Bekannt grün, Unbekannt gelb, Neu blau, Offline rot und Doppelte IPs gelb nur bei Anzahl > 0, Alle neutral
- Geräte: Suche (inkl. CIDR wie `10.0.0.0/24`)/Filtern/Sortieren, Spalten ein-/ausblenden. Name, Notizen und „Bekannt“ direkt in der Liste ändern (sofort gespeichert), Tags in der Detailansicht. Klick auf die IPv4-Adresse oder Doppelklick auf die Zeile öffnet das Detail
- Link auf ein Gerät: Ein geöffnetes Gerät hat eine eigene Adresse (`https://<lxc-ip>:5001/?device=12`, die Zahl ist die Geräte-ID). Sie taugt als Lesezeichen oder zum Weitergeben, Zurück/Vor im Browser funktionieren, und sie bleibt über die Login-Seite erhalten. Eine unbekannte ID öffnet die Geräteliste
- Statistik-Kacheln als Single-Select-Filter (Alle / Bekannt / Unbekannt / Offline / Neu 24h / Doppelte IPs); Offline nutzt `offline_threshold_hours`
- Tags: freie Gruppierung (`iot`, `gast`, `infra`, …) mit Filter-Dropdown
- Gerätedetail: Timeline-Chart (letzte 50 Events), OS/Dienste/HTTP/TLS/UPnP/SMB, OPNsense- + externe Daten, Verlauf
- Export: „Export CSV“ / „Export JSON“ neben den Filtern speichern alle Geräte des aktuellen Filters in der aktuellen Sortierung (`netwatcher-devices.csv`/`.json`). In der CSV bekommen Werte, die mit `=`, `+`, `-` oder `@` beginnen, ein `'` vorangestellt, damit Tabellenprogramme sie nicht als Formel ausführen; JSON bleibt unverändert
- Konfiguration: IP-Bereiche (Komma-getrennt für VLANs), Interface, Scan-Intervall, Detail-Scan-Intervall, Offline-Schwelle, Port-Change-Alerts, Gotify, OPNsense (URL/Key/Secret + Intervall in Stunden), MQTT, REST-API-Token, Verlaufs-Retention (Tage), Datumsformat (auto aus Sprache), Zeitzone
- Secrets (API/Token/Passwort-Felder) sind maskiert: leer = bisherigen Wert behalten
- Buttons „Scan jetzt“ / „Detail-Scan“ / „Profil-Scan starten“ starten einen Scan von Hand. Eine Zeile unter der Werkzeugleiste zeigt allen Nutzern Fortschritt, Ergebnis oder Fehler. Ein Scan aus der Oberfläche zur Zeit; Geräte-Scans sind abbrechbar (wirkt nach dem laufenden Gerät), der ARP-Scan nicht. Timer-Scans laufen unabhängig und erscheinen dort nicht. Scans aus der Oberfläche laufen im Dienst `netwatcher-ui.service`: Ein Neustart bricht sie ab
- Scan-Profile: Schnellscan (Top-20-Ports), Detailscan (OS + Dienste) und Vollscan (alle TCP-Ports) über die Geräteliste
- OPNsense-Dnsmasq-Integration: statische DHCP-Hosts und aktive Leases über die API auslesen, IPv4/IPv6 zusammenführen und per MAC abgleichen (gedrosselt, `--force` umgeht)
- arpwatch: lokale Datei (Default `/var/lib/arpwatch/arp.dat`, pro Interface z.B. `eth0.dat` möglich), Abgleich per MAC
- Externe Integrationen: LibreNMS REST-API und Greenbone-Report-URL; alle optional und über die Konfiguration synchronisierbar
- LibreNMS und Greenbone sind standardmäßig ausgeblendet. Aktivierung erfolgt serverseitig mit `NETWATCHER_REMOTE_INTEGRATIONS=1` beim Installer beziehungsweise beim systemd-Update.
- Herstelleransicht mit Anzahl der Geräte, Suche, Sortierung; Doppelklick filtert die Geräteliste
- Health: unauthentifiziertes `GET https://<lxc-ip>:5001/healthz` → `{"status":"ok","db":"ok","version":...}` für Monitoring/systemd-Probes

## Web-Oberfläche (uikit)

Oberfläche auf Basis von [uikit](https://github.com/bkemmler/uikit) als eigener Prozess
(`python -m netwatcher ui`, Dienst `netwatcher-ui.service`, Port `ui_bind_port` = 5001). Voraussetzung:
uikit nach `.uikit` klonen (getestet mit Commit `8bf1c89` (0.21.0), älteren fehlen Links auf Geräte und das Tab-Symbol; nicht committen, nichts darin ändern).
Login über uikit, Benutzer in `ui-users.json` neben der DB (0600); ohne diese Datei startet die UI
nicht. HTTPS, wenn `ui.crt`/`ui.key` neben der DB liegen (`install.sh` erzeugt ein selbstsigniertes
Paar). Alte Flask-Logins (bcrypt) werden nicht übernommen, neu anlegen:

```sh
sudo -u netwatcher NETWATCHER_DB=/opt/netwatcher/data/netwatcher.db \
  /opt/netwatcher/app/.venv/bin/python -m netwatcher add-user <name>
```

Derselbe Prozess liefert Export, REST-API und `/healthz` (uikit `route` und `download`); Flask und
gunicorn sind seit v1.11.0 entfernt.

Geheimnisse in der Konfiguration (API-Token, Passwörter, Keys) sind uikit-Geheimfelder: Der
getippte Text kommt nie in den gemeinsamen UI-Zustand und geht nur mit einem Klick (*Speichern*,
*Benutzer anlegen*) an den Server. Leer lassen = gespeicherten Wert behalten. Jeder andere Klick
im Fenster leert getippte Geheimnisse, also direkt danach speichern.

Details, Konfigurationsschlüssel und Prüfbefehl: Abschnitt „Web UI“ in `README.md`.

## CLI-Kommandos

```sh
python -m netwatcher init-db              # DB initialisieren
python -m netwatcher add-user <name>      # Web-UI-Benutzer in ui-users.json anlegen (Abfrage, min. 12 Zeichen)
python -m netwatcher add-user <name> --password-file /tmp/pw  # nicht-interaktiv (0600-Datei)
python -m netwatcher scan                 # arp-Scan jetzt (wie timer)
python -m netwatcher detail-scan          # nmap-Detail für alle Geräte
python -m netwatcher cleanup-history      # Verlauf älter als Retention löschen (erster pro Gerät bleibt)
python -m netwatcher opnsense-sync        # OPNsense Dnsmasq-Hosts synchronisieren (gedrosselt)
python -m netwatcher opnsense-sync --force  # Drosselung umgehen
python -m netwatcher arpwatch-sync        # nur arpwatch-Datei synchronisieren
python -m netwatcher profile-scan --profile quick   # Top-20-Ports
python -m netwatcher profile-scan --profile detail  # OS und Dienste
python -m netwatcher profile-scan --profile full    # alle TCP-Ports
python -m netwatcher integrations-sync              # arpwatch, LibreNMS, Greenbone
python -m netwatcher mqtt-sync                      # alle Geräte an MQTT publizieren
python -m netwatcher ui [--host H] [--port P]       # Web-Oberfläche, REST-API, /healthz (braucht .uikit und einen Benutzer)
```

## Tests

```sh
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests/ -v
```

Tests laufen vollständig offline (arp-scan-Fixtures statt Echt-Scans,
Gotify-Endpoint und MQTT-Client werden gemockt).

## Datenbank-Schema

Siehe `netwatcher/db.py` (`SCHEMA_VERSION = 8`, SQLite WAL-Modus). Die Tabellen:
- `devices`: alle jemals gefundenen Geräte (eindeutig über MAC)
- `scan_history`: jeder Scan-Eintrag pro Gerät + Typ (`arp`/`detail`/`offline`/`profile:*`)
- `config`: Key/Value-Konfig (in Web-UI editierbar, inkl. `language`, `opnsense_interval_hours`, `history_retention_days`)
- `users`: seit dem uikit-Login ungenutzt (Logins in `ui-users.json`); bleibt, damit alte Datenbanken keine Migration brauchen
- `tags` / `device_tags`: Geräte-Gruppierung (n:m)

## Gotify

In der Web-UI unter *Konfiguration*:
- `Gotify Server URL` (z.B. `https://gotify.example.com`)
- `App Token` (Gotify-App-Token, nicht Client-Token! Leer = behalten)
- `Adresse dieser Oberfläche` (z.B. `https://watcher.lan:5001`, muss mit `http://` oder `https://` beginnen): Meldungen
  enthalten dann einen Link auf das Gerät, Antippen der Benachrichtigung öffnet es. Leer = Meldungen ohne Link
- "Test-Nachricht senden" prüft die Verbindung; sie nutzt die gespeicherten Werte und enthält die Adresse, also vorher speichern

Drei Alert-Typen (je einzeln schaltbar): neue Geräte, Geräte länger offline als
`offline_threshold_hours`, sowie neu erkannte offene Ports. Nachrichten in der
konfigurierten `language`.

## MQTT / Home Assistant

In der Web-UI unter *Konfiguration*:
- Aktivieren + Broker-Host/Port, optional Benutzer/Passwort, Client-ID
- `Topic Prefix` (Default `netwatcher`): Status unter `<prefix>/<mac>/state`, Attribute unter `<prefix>/<mac>/attributes`
- `Discovery Prefix` (Default `homeassistant`): HA-`device_tracker`-Discovery. **Leer lassen zum Deaktivieren** (nur State/Attribute werden publiziert).

Geräte melden `online`/`offline` (offline = länger als 24 h nicht gesehen). Jeder
Scan nutzt eine einzige persistente MQTT-Verbindung pro Lauf.

## REST API

In *Konfiguration* aktivieren und Token generieren (wird einmal angezeigt). Die API läuft im
Prozess der Web-UI (Port 5001, HTTPS mit dem UI-Zertifikat; beim selbstsignierten `-k` oder
`--cacert ui.crt`) und braucht keinen Login, nur das Token im Header (`X-API-Token` oder
`Authorization: Bearer`):

```sh
curl -k -H 'X-API-Token: <token>' https://<lxc-ip>:5001/api/v1/devices
curl -k -H 'Authorization: Bearer <token>' https://<lxc-ip>:5001/api/v1/stats
```

| Endpoint | Parameter | Antwort |
|---|---|---|
| `GET /api/v1/devices` | `q`, `known` (1/0), `vendor`, `tag`, `sort`, `dir`, `page`, `page_size` (max. 1000) | `{"total","page","page_size","devices"}` |
| `GET /api/v1/device?id=N` | `id` | Gerät mit den letzten 5 Verlaufseinträgen, sonst `404 {"error":"not found"}` |
| `GET /api/v1/history?device_id=N` | `device_id`, `limit` (max. 100, Default 20) | `{"device_id","history"}` |
| `GET /api/v1/stats` | – | `{"total","manufacturers"}` |

Fehler einheitlich `401 {"error":"unauthorized"}` (API aus, kein oder falsches Token).

**Geändert in v1.11.0** (Skripte anpassen): Port 5000 → 5001 mit HTTPS;
`/api/v1/devices/<id>` → `/api/v1/device?id=<id>`; `/api/v1/history/<id>` →
`/api/v1/history?device_id=<id>` (uikit-Routen kennen keine Platzhalter, `FRAMEWORK-GAPS.md` G16);
das Token im Query-String (`?token=`) wird nicht mehr angenommen.

## Sicherheitshinweise

- Web-UI: Login Pflicht (uikit-Sessions mit Leerlauf-Timeout), HTTPS über `ui.crt`/`ui.key`; API-Antworten mit `Cache-Control: no-store` und `nosniff`, Token-Vergleich in konstanter Zeit
- Passwörter: min. 12 Zeichen; `--password`-Flag ist unsicher (sichtbar in `ps`), `--password-file` nutzen
- `ui-users.json` und `ui.key` haben Rechte 0600, Besitzer `netwatcher`
- DB-Datei und `/etc/default/netwatcher` auf `640`/`750` lassen (nur `netwatcher`-Gruppe); Secrets liegen plaintext in SQLite — Backups verschlüsseln
