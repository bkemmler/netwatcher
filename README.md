# Netwatcher (v1.10.0)

Network device scanner for Proxmox LXC (Debian 13 / Trixie).
Scans the local network every 5 minutes for new devices (`arp-scan`),
runs detailed scans (`nmap -O -sV`) every 6 hours, syncs OPNsense Dnsmasq data
every hour (configurable) and the local arpwatch file every 15 minutes.
Everything is stored in SQLite and presented in a web UI with search, filter,
export and configuration. New, offline or port-changed devices trigger a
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
- Web UI host/port
- Admin username and password (min. 12 characters)

Afterwards all systemd units are active and the web UI is reachable.
Every `install.sh` / `install.sh --update` run also refreshes missing Python
dependencies (`pip install --upgrade -r requirements.txt`).

**Non-interactive installation** (CI/automation):

```sh
INTERACTIVE=0 bash scripts/install.sh
```

**After a code update, only update units + web service:**

```sh
bash scripts/install.sh --update
```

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
export NETWATCHER_SECRET="$(openssl rand -hex 32)"  # min. 32 chars, required
install -d -m 750 -o netwatcher -g netwatcher /opt/netwatcher/data

sudo -u netwatcher bash -lc "
  export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  set -a; source /etc/default/netwatcher 2>/dev/null; set +a
  export NETWATCHER_DB=$NETWATCHER_DB
  cd /opt/netwatcher/app
  .venv/bin/python -m netwatcher init-db
  .venv/bin/python -m netwatcher add-user admin  # prompts for password (min. 12)
"
chmod 640 /opt/netwatcher/data/netwatcher.db
chown netwatcher:netwatcher /opt/netwatcher/data/netwatcher.db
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
| `__GUNICORN_BIN__` | `/opt/netwatcher/app/.venv/bin/gunicorn` |
| `__NETWATCHER_SECRET__` | `<Secret from Setup step>` |
| `__WEB_BIND__` | `0.0.0.0` |
| `__WEB_PORT__` | `5000` |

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
      -e "s|__GUNICORN_BIN__|/opt/netwatcher/app/.venv/bin/gunicorn|g" \
      -e "s|__NETWATCHER_SECRET__|$NETWATCHER_SECRET|g" \
      -e "s|__WEB_BIND__|0.0.0.0|g" \
      -e "s|__WEB_PORT__|5000|g" \
      $f > /etc/systemd/system/$(basename $f)
done

cp scripts/netwatcher-*.timer /etc/systemd/system/

systemctl daemon-reload
mkdir -p /opt/netwatcher/data
chown -R netwatcher:netwatcher /opt/netwatcher/data
systemctl enable --now netwatcher-web.service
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

- **Web UI**: `http://<lxc-ip>:5000/`
- Login with the created user (session 12 h, `HttpOnly`/`SameSite=Lax`)
- Language: auto-detected from browser (`Accept-Language`), switch via navbar DE/EN, stored in cookie and `language` config (also used for Gotify/MQTT notifications)
- Devices: search (incl. CIDR like `10.0.0.0/24`)/filter/sort, show/hide columns, inline editing (name/status/notes/tags)
- Dashboard cards act as single-select filters (All / Known / Unknown / Offline / New 24h / Duplicate IPs); Offline uses the configured `offline_threshold_hours`
- Tags: free grouping (`iot`, `guest`, `infra`, …) with filter dropdown
- Device detail: timeline chart (last 50 events), OS/services/HTTP/TLS/UPnP/SMB, OPNsense + external data, history
- Export: CSV/JSON via buttons in device list
- Configuration: IP ranges (comma-separated for VLANs), interface, scan interval, detail scan interval, offline threshold, port-change alerts, Gotify, OPNsense (URL/key/secret + interval in hours), MQTT, REST API token, history retention (days), date format (auto from language), timezone
- Secrets (API/token/password fields) are masked in the UI: empty = keep existing value
- "Scan now" / "Detail scan" buttons trigger manual scans (POST)
- Scan profiles: Quick (top 20 ports), Detail (OS + services) and Full (all TCP ports) via device list
- OPNsense Dnsmasq integration: read static DHCP hosts and active leases via API, merge IPv4/IPv6 and match by MAC (throttled, `--force` bypasses)
- arpwatch: local file (default `/var/lib/arpwatch/arp.dat`, per-interface e.g. `eth0.dat` possible) merged by MAC
- External integrations: LibreNMS REST API and Greenbone report URL; all optional and syncable via configuration
- LibreNMS and Greenbone are hidden by default. Enable server-side with `NETWATCHER_REMOTE_INTEGRATIONS=1` during install or systemd update.
- Manufacturers page with device counts, search, sorting and direct manufacturer filter in device list
- Health: unauthenticated `GET /healthz` → `{"status":"ok","db":"ok","version":...}` for monitoring/systemd probes

## New UI (uikit, pilot)

A second front end built on [uikit](https://github.com/bkemmler/uikit) runs as its own process
next to Flask. It covers devices, manufacturers, device detail and configuration (incl. creating
login users). The old Flask pages stay until the new UI is accepted; Flask stays for login, `/ui`,
REST API, `/healthz` and export.

**Prerequisite:** clone uikit into `.uikit` in the project folder (not committed, listed in
`.gitignore`; do not modify it). Tested with commit `fd5c381`:

```sh
git clone https://github.com/bkemmler/uikit.git .uikit
git -C .uikit checkout fd5c381
```

Clone it before copying the project to the server; `install.sh` copies `.uikit` along.

**Start:**

```sh
NETWATCHER_DB=/opt/netwatcher/data/netwatcher.db .venv/bin/python -m netwatcher ui   # [--host H] [--port P]
```

On the server `install.sh` (also `--update`) installs and starts `netwatcher-ui.service`
(user `netwatcher`, same placeholders as the other units).

**Access:** open the Flask UI, log in, click "New UI" (route `/ui`). `/ui` reads the access token
from `ui.token` next to the DB (mode 0600, new token on every start) and redirects to
`http://<host>:<ui_bind_port>/#token=…`. Without the token the uikit page refuses the connection.
Restarting `netwatcher-ui` revokes all open sessions. No TLS: token and data are readable on the LAN.

| Config key | Default | Meaning |
|---|---|---|
| `ui_bind_host` | `0.0.0.0` | Bind address of the uikit process |
| `ui_bind_port` | `5001` | Port of the uikit process |
| `web_public_url` | empty | Flask address, set automatically on each `/ui` visit; used for the CSV/JSON export links |

Files: template `netwatcher/ui/netwatcher.ui.json`, texts `netwatcher/ui/i18n/{de,en}.json`,
initial state `netwatcher/ui/state.json`, logic `netwatcher/ui/app.py`. Missing framework
features and their workarounds: `FRAMEWORK-GAPS.md`. Check the template with:

```sh
python3 .uikit/tools/uikit_check.py netwatcher/ui/netwatcher.ui.json --state netwatcher/ui/state.json
```

## CLI commands

```sh
python -m netwatcher init-db              # initialize DB
python -m netwatcher add-user <name>      # create web UI user (prompts, min. 12 chars)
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
python -m netwatcher serve                          # Flask dev server (test only)
python -m netwatcher ui [--host H] [--port P]       # new uikit UI (needs .uikit, see above)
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
- `users`: web UI logins (bcrypt hashes)
- `tags` / `device_tags`: device grouping (many-to-many)

## Gotify

In the web UI under *Configuration*:
- `Gotify Server URL` (e.g. `https://gotify.example.com`)
- `App Token` (Gotify app token, not client token! Left empty = keep existing)
- "Send test message" checks the connection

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

Enable in *Configuration* and generate a token (shown once). Auth via header
only (query `?token=` is deprecated):

```sh
curl -H 'X-API-Token: <token>' http://<lxc-ip>:5000/api/v1/devices
curl -H 'Authorization: Bearer <token>' http://<lxc-ip>:5000/api/v1/stats
```

Endpoints: `GET /api/v1/devices`, `GET /api/v1/devices/<id>`,
`GET /api/v1/history/<id>`, `GET /api/v1/stats`. Failures return uniform
`401 {"error":"unauthorized"}`.

## Security notes

- `NETWATCHER_SECRET` (min. 32 chars) is required; the app fails closed without it
- Passwords: min. 12 characters; `--password` CLI flag is insecure (visible in `ps`), use `--password-file`
- State-changing UI actions (scan/logout) are POST-only; sessions refresh on each request
- DB file and `/etc/default/netwatcher` should stay `640`/`750` (`netwatcher` group only); secrets are stored plaintext in SQLite — encrypt backups
