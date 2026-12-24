# Netwatcher (v1.15.0)

Network device scanner for Proxmox LXC (Debian 13 / Trixie).
Scans the local network every 5 minutes for new devices (`arp-scan`),
runs detailed scans (`nmap -O -sV`) every 6 hours, syncs OPNsense Dnsmasq data
every hour (configurable) and the local arpwatch file every 15 minutes.
Everything is stored in SQLite and presented in a web UI with search, filter
and configuration, plus a REST API. New, offline or port-changed devices trigger a
Gotify notification; all devices can be published to MQTT for Home Assistant.

Language: English (German version: [README.de.md](README.de.md)) — UI supports DE/EN with browser auto-detection and cookie persistence (switch via navbar).

## Requirements (in LXC)

- Debian 13 (Trixie) – Python 3.12+
- `arp-scan`, `nmap`, `arpwatch`, `sudo` (container needs `CAP_NET_RAW`)
- `python3-venv`

> LXC must allow `CAP_NET_RAW`, otherwise `arp-scan` cannot send Layer-2
> packets. In the Proxmox container config (`/etc/pve/lxc/CTID.conf`)
> ensure no `lxc.cap.drop` contains `net_raw`. Unprivileged
> containers additionally need `/dev/net/just_network_access` – usually
> `CAP_NET_RAW` up to `25` is sufficient.

## Installation (automatic)

The installer `scripts/install.sh` performs all steps automatically:

```sh
# as root in LXC
bash scripts/install.sh
```

The installer asks interactively for:
- System user (default: `netwatcher`)
- Directories (default: `/opt/netwatcher`)
- Admin username and password (min. 12 characters)

Afterwards all systemd units are active and the web UI is reachable.
Every `install.sh` / `install.sh --update` run also refreshes missing Python
dependencies (`pip install --upgrade -r requirements.txt`).

**Non-interactive installation** (CI/automation):

```sh
INTERACTIVE=0 bash scripts/install.sh
```

**After a code update, only update units + web UI:**

```sh
bash scripts/install.sh --update
```

Since v1.11.0 there is no Flask/gunicorn service any more: `--update` stops and removes the old
`netwatcher-web.service` (port 5000). REST API and `/healthz` are served by the web UI on port 5001
(HTTPS), see [REST API](#rest-api).

**Uninstall:**

```sh
bash scripts/install.sh --uninstall
```

## Manual installation

```sh
# as root in LXC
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
  .venv/bin/python -m netwatcher add-user admin  # prompts for password (min. 12), writes ui-users.json
"
chmod 640 /opt/netwatcher/data/netwatcher.db
chown netwatcher:netwatcher /opt/netwatcher/data/netwatcher.db

# TLS for the web UI (install.sh does this; any own certificate works too)
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$(hostname -f)" \
  -keyout /opt/netwatcher/data/ui.key -out /opt/netwatcher/data/ui.crt
chown netwatcher:netwatcher /opt/netwatcher/data/ui.key /opt/netwatcher/data/ui.crt
chmod 600 /opt/netwatcher/data/ui.key
```

Non-interactive user creation without password in the process list:

```sh
printf '%s' 'secret-password' > /tmp/pw && chmod 600 /tmp/pw
.venv/bin/python -m netwatcher add-user admin --password-file /tmp/pw
rm -f /tmp/pw
```

## systemd units (manual)

Templates in `scripts/` contain placeholders (`__NETWATCHER_USER__` etc.).
The `install.sh` installer fills them automatically. For manual installation:

| Placeholder | Example |
|---|---|
| `__NETWATCHER_USER__` | `netwatcher` |
| `__NETWATCHER_DIR__` | `/opt/netwatcher/app` |
| `__NETWATCHER_DB__` | `/opt/netwatcher/data/netwatcher.db` |
| `__NETWATCHER_DB_DIR__` | `/opt/netwatcher/data` |
| `__NETWATCHER_BIN__` | `/opt/netwatcher/app/.venv/bin/python -m netwatcher` |
| `__NETWATCHER_REMOTE_INTEGRATIONS__` | `0` |

| Timer | Schedule | Job |
|---|---|---|
| `netwatcher-scan.timer` | every 5 min | `scan` (arp discovery) |
| `netwatcher-detail.timer` | every 6 h | `detail-scan` (nmap) |
| `netwatcher-opnsense.timer` | every 1 h | `opnsense-sync` (interval additionally throttled via `opnsense_interval_hours`) |
| `netwatcher-arpwatch.timer` | every 15 min (fixed) | `arpwatch-sync` (local file, no interval config) |
| `netwatcher-history-cleanup.timer` | daily 03:15 | `cleanup-history` (retention, default 30 days) |

```sh
# Replace placeholders via sed (example: SERVICEFILE)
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

Scan/detail units run as `root` (need `CAP_NET_RAW`) with `flock` overlap protection;
opnsense/arpwatch/cleanup run as the `netwatcher` user. Timers use
`RandomizedDelaySec` to avoid boot-time contention.

## Usage

- **Web UI**: `https://<lxc-ip>:5001/` (uikit, see below). Accept the self-signed certificate once in the browser.
- Login with a user created by `add-user` or in *Configuration*; "Log out" in the toolbar
- Language: the `language` config is the start language (also used for Gotify/MQTT notifications); the DE/EN switch in the UI changes it for the logged-in user only and is remembered. Limit: only the entry "All" in the tag filter stays in the start language
- Several users at once: search, filters, sort, columns, open tab and device detail are kept per user. Column widths, sort order, hidden columns and language survive a restart (`ui-view.json` next to the DB); search, filters and the open device do not. *View → Reset view* restores the default columns, widths and sort order, the language stays. Saving reloads the device table and shows the toast only for the user who clicked; the stat tiles update for everybody, other users see new rows on their next click or filter. A device another user has open in the detail view shows the old values until it is opened again
- Devices: search (incl. CIDR like `10.0.0.0/24`)/filter/sort, show/hide columns. Name, notes and "Known" can be edited directly in the list and are saved at once; tags are edited in the detail view. A click on the IPv4 address or a double-click on the row opens the detail view
- Link to a device: an open device has its own address (`https://<lxc-ip>:5001/?device=12`, the number is the device ID). It can be bookmarked or sent to someone, Back/Forward of the browser work, and it survives the login page. An unknown ID opens the device list
- Stat tiles act as single-select filters (All / Known / Unknown / Offline / New 24h / Duplicate IPs); Offline uses the configured `offline_threshold_hours`. Colours: Known green, Unknown yellow, New blue, Offline red and Duplicate IPs yellow only while their count is above 0, All neutral
- Tags: free grouping (`iot`, `guest`, `infra`, …) with filter dropdown
- Device detail: timeline chart (last 50 events), OS/services/HTTP/TLS/UPnP/SMB, OPNsense + external data, history
- Export: "Export CSV" / "Export JSON" next to the filters save all devices of the current filter in the current sort order (`netwatcher-devices.csv`/`.json`). In the CSV, values starting with `=`, `+`, `-` or `@` get a leading `'` so that spreadsheets do not run them as formulas; the JSON is unchanged
- Configuration: IP ranges (comma-separated for VLANs), interface, scan interval, detail scan interval, offline threshold, port-change alerts, Gotify, OPNsense (URL/key/secret + interval in hours), MQTT, REST API token, history retention (days), date format (auto from language), timezone
- Secrets (API/token/password fields) are masked in the UI: empty = keep existing value
- "Scan now" / "Detail scan" / profile scan buttons start a manual scan. A line below the toolbar shows progress, result or error to all users. One UI scan at a time; device scans can be cancelled (takes effect after the current device), the ARP scan cannot. Timer scans are independent and not shown there. UI scans run inside `netwatcher-ui.service`: restarting it aborts a running one
- Scan profiles: Quick (top 20 ports), Detail (OS + services) and Full (all TCP ports) via device list
- OPNsense Dnsmasq integration: read static DHCP hosts and active leases via API, merge IPv4/IPv6 and match by MAC (throttled, `--force` bypasses)
- arpwatch: local file (default `/var/lib/arpwatch/arp.dat`, per-interface e.g. `eth0.dat` possible) merged by MAC
- External integrations: LibreNMS REST API and Greenbone report URL; all optional and syncable via configuration
- LibreNMS and Greenbone are hidden by default. Enable server-side with `NETWATCHER_REMOTE_INTEGRATIONS=1` during install or systemd update.
- Manufacturers view with device counts, search, sorting; double-click filters the device list
- Health: unauthenticated `GET https://<lxc-ip>:5001/healthz` → `{"status":"ok","db":"ok","version":...}` for monitoring/systemd probes

## Web UI (uikit)

The web UI is built on [uikit](https://github.com/bkemmler/uikit) and runs as its own process
(`netwatcher-ui.service`, port 5001). It covers devices, manufacturers, device detail and
configuration (incl. creating login users), the device export, the REST API and `/healthz`
(uikit `route` and `download`). Flask and gunicorn are gone since v1.11.0.

**Prerequisite:** clone uikit into `.uikit` in the project folder (not committed, listed in
`.gitignore`; do not modify it). Tested with commit `8bf1c89` (0.21.0; older ones lack
device links and the tab icon):

```sh
git clone https://github.com/bkemmler/uikit.git .uikit
git -C .uikit checkout 8bf1c89
```

Clone it before copying the project to the server; `install.sh` copies `.uikit` along.

**Start:**

```sh
NETWATCHER_DB=/opt/netwatcher/data/netwatcher.db .venv/bin/python -m netwatcher ui   # [--host H] [--port P]
```

On the server `install.sh` (also `--update`) installs and starts `netwatcher-ui.service`
(user `netwatcher`, same placeholders as the other units).

**Login:** users live in `ui-users.json` next to the DB (mode 0600, scrypt hashes, written by
uikit). Names are lower case (`a-z 0-9 . _ @ -`), passwords min. 12 characters. Create the first
user as the service user, later ones also in *Configuration*; new users can log in without a restart:

```sh
sudo -u netwatcher NETWATCHER_DB=/opt/netwatcher/data/netwatcher.db \
  /opt/netwatcher/app/.venv/bin/python -m netwatcher add-user <name>
```

Without `ui-users.json` the UI refuses to start. Logins from the old Flask UI (bcrypt, table
`users`) are not migrated; create them again.

**TLS:** if `ui.crt` and `ui.key` exist next to the DB, the UI serves HTTPS (session cookie
`Secure`). `install.sh` creates a self-signed pair (10 years); replace both files with your own
certificate if you like and restart `netwatcher-ui`. Without the pair the UI falls back to HTTP.

**Secrets in the configuration** (API token, passwords, keys) are uikit secret inputs: the typed
text never enters the shared UI state and is sent only with a button click (*Save*, *Add user*).
An empty field keeps the stored value. Clicking any other button in the window also clears
typed secrets, so save right after typing them.

| Config key | Default | Meaning |
|---|---|---|
| `ui_bind_host` | `0.0.0.0` | Bind address of the uikit process |
| `ui_bind_port` | `5001` | Port of the uikit process |
| `ui_url` | empty | Address of this UI as your devices reach it, for the links in Gotify messages (see [Gotify](#gotify)); editable in *Configuration* |

Files: template `netwatcher/ui/netwatcher.ui.json`, texts `netwatcher/ui/i18n/{de,en}.json`,
initial state `netwatcher/ui/state.json`, logic `netwatcher/ui/app.py`. Missing framework
features and their workarounds: `FRAMEWORK-GAPS.md`. Check the template with:

```sh
python3 .uikit/tools/uikit_check.py netwatcher/ui/netwatcher.ui.json --state netwatcher/ui/state.json
```

## CLI commands

```sh
python -m netwatcher init-db              # initialize DB
python -m netwatcher add-user <name>      # create web UI user in ui-users.json (prompts, min. 12 chars)
python -m netwatcher add-user <name> --password-file /tmp/pw  # non-interactive (0600 file)
python -m netwatcher scan                 # run arp scan now (like timer)
python -m netwatcher detail-scan          # nmap detail for all devices
python -m netwatcher cleanup-history      # delete history older than retention (keeps first per device)
python -m netwatcher opnsense-sync        # sync OPNsense Dnsmasq hosts (throttled)
python -m netwatcher opnsense-sync --force  # bypass interval throttle
python -m netwatcher arpwatch-sync        # sync arpwatch file only
python -m netwatcher profile-scan --profile quick   # top 20 ports
python -m netwatcher profile-scan --profile detail  # OS and services
python -m netwatcher profile-scan --profile full    # all TCP ports
python -m netwatcher integrations-sync              # arpwatch, LibreNMS, Greenbone
python -m netwatcher mqtt-sync                      # publish all devices to MQTT
python -m netwatcher ui [--host H] [--port P]       # web UI, REST API, /healthz (needs .uikit and a user, see above)
```

## Tests

```sh
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests/ -v
```

Tests run fully offline (arp-scan fixtures instead of real scans,
Gotify endpoint and MQTT client are mocked).

## Database schema

See `netwatcher/db.py` (`SCHEMA_VERSION = 8`, SQLite WAL mode). Tables:
- `devices`: all ever found devices (unique by MAC)
- `scan_history`: each scan per device + type (`arp`/`detail`/`offline`/`profile:*`)
- `config`: key/value config (editable in web UI, includes `language`, `opnsense_interval_hours`, `history_retention_days`)
- `users`: unused since the uikit login (logins are in `ui-users.json`); kept so old databases need no migration
- `tags` / `device_tags`: device grouping (many-to-many)

## Gotify

In the web UI under *Configuration*:
- `Gotify Server URL` (e.g. `https://gotify.example.com`)
- `App Token` (Gotify app token, not client token! Left empty = keep existing)
- `Address of this UI` (e.g. `https://watcher.lan:5001`, must start with `http://` or `https://`): messages then
  contain a link to the device, and tapping the notification opens it. Empty = messages without a link
- "Send test message" checks the connection; it uses the saved values and contains the address, so save first

Three alert types (each toggleable): new devices, devices offline longer than
`offline_threshold_hours`, and newly detected open ports. Messages use the
configured `language`.

## MQTT / Home Assistant

In the web UI under *Configuration*:
- Enable + broker host/port, optional username/password, client ID
- `Topic prefix` (default `netwatcher`): state at `<prefix>/<mac>/state`, attributes at `<prefix>/<mac>/attributes`
- `Discovery prefix` (default `homeassistant`): HA `device_tracker` discovery configs. **Leave empty to disable discovery** (only state/attributes are published).

Devices publish `online`/`offline` (offline = not seen for >24 h). Every scan
reuses a single persistent MQTT connection per run.

## REST API

Enable in *Configuration* and generate a token (shown once). The API runs in the web UI process
(port 5001, HTTPS with the UI certificate; `-k` or `--cacert ui.crt` for the self-signed one) and
needs no login, only the token in a header (`X-API-Token` or `Authorization: Bearer`):

```sh
curl -k -H 'X-API-Token: <token>' https://<lxc-ip>:5001/api/v1/devices
curl -k -H 'Authorization: Bearer <token>' https://<lxc-ip>:5001/api/v1/stats
```

| Endpoint | Parameters | Answer |
|---|---|---|
| `GET /api/v1/devices` | `q`, `known` (1/0), `vendor`, `tag`, `sort`, `dir`, `page`, `page_size` (max 1000) | `{"total","page","page_size","devices"}` |
| `GET /api/v1/device?id=N` | `id` | device with its last 5 history entries, or `404 {"error":"not found"}` |
| `GET /api/v1/history?device_id=N` | `device_id`, `limit` (max 100, default 20) | `{"device_id","history"}` |
| `GET /api/v1/stats` | – | `{"total","manufacturers"}` |

Failures return a uniform `401 {"error":"unauthorized"}` (API disabled, no token, wrong token).

**Changed in v1.11.0** (update your scripts): port 5000 → 5001 with HTTPS;
`/api/v1/devices/<id>` → `/api/v1/device?id=<id>`; `/api/v1/history/<id>` →
`/api/v1/history?device_id=<id>` (uikit routes have no path placeholders, `FRAMEWORK-GAPS.md` G16);
the token in the query string (`?token=`) is no longer accepted.

## Security notes

- Web UI: login required (uikit sessions, idle timeout), HTTPS with `ui.crt`/`ui.key`; API answers carry `Cache-Control: no-store` and `nosniff`, the token is compared in constant time
- Passwords: min. 12 characters; `--password` CLI flag is insecure (visible in `ps`), use `--password-file`
- `ui-users.json` and `ui.key` are mode 0600, owned by `netwatcher`
- DB file and `/etc/default/netwatcher` should stay `640`/`750` (`netwatcher` group only); secrets are stored plaintext in SQLite — encrypt backups
