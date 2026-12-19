# Framework gaps (uikit) found by NetWatcher

uikit commit used: `d5ebb26` (gaps first reported against `29fd311`). Nothing here is rebuilt
inside NetWatcher; each gap lists the interim workaround.

Closed upstream in `900f8ea`/`fd5c381`: G4 (column `visible`), G5 (column `badges`), G9 (chart
`stepped`, `y_labels`), G10 (input `suggestions`), G11 (`stat` tile). They stay listed for history;
all five are used by the device views.

Closed upstream in `540df24` (login option, `users=`/`tls=`): G1 and G3. Not used by NetWatcher yet;
the Flask login stays the gate until switching is decided (separate user file with scrypt, TLS
certificate needed). Still open: G2, G6, G7, G8, G12, G13, G14.

| # | Missing | Needed for | Urgency | Workaround for now |
|---|---|---|---|---|
| G1 | Per-user login, logout and token revocation in the uikit process | Access control on the LAN; today one token per process start, logout in Flask does not revoke it | medium | Flask login stays the gate: `/ui` (login required) reads the token file (0600) and redirects with `#token=`. Restarting `netwatcher ui` revokes all access. |
| G2 | Separate state per browser/user (state is shared by all tabs) | Two users filtering or selecting at the same time see each other's search, selection and tab | medium | Accept for a single-admin tool; keep shared paths few (search, selection). |
| G3 | TLS for the uikit server | Token and data are readable on the LAN without TLS | medium | LAN only, as decided; a reverse proxy would have to be clarified before it is built. |
| G4 | Column chooser for tables | Device list: user picks visible columns (old UI has it) | low | Fixed column set in the template. |
| G5 | Cell colour / badges per cell (status, tags) | Device list: online/offline, new, duplicate IP, tags as badges | medium | Plain text values (e.g. "online", "⚠"). |
| G6 | Inline editing of several rows (bulk edit) | Device list: mark several devices known, set tags | low | Edit one device at a time in the detail view. |
| G7 | File download / export from an event | Device export CSV/JSON | low | `richtext` link to the Flask `/export` route (login cookie of Flask applies). The uikit process does not know Flask's address (richtext needs absolute links), so `/ui` stores it as config `web_public_url`; the links stay hidden until `/ui` was visited once. |
| G8 | Deep link to a view/record (URL per device) | Bookmarks, links from Gotify/MQTT messages to a device | low | Links keep pointing to the old Flask detail page until removal. |
| G9 | Step line and custom Y-axis labels in `chart` | Device history (online/offline over time) | low | Line chart with 0/1 values. |
| G10 | Autocomplete input (suggestion list) | Vendor filter in device list | low | `select` bound to the vendor list. |
| G11 | Clickable stat tiles / cards | Device list statistic filters (all, known, unknown, offline, new, duplicate IPs) | low | Buttons showing the counts. |
| G12 | Active/selected marker for `stat` tiles | Show which statistic filter is active (old UI highlights the card) | low | The status `select` next to the search shows the active filter; a second click on a tile clears it. |
| G13 | `visible`/`enabled` for a `tab` | Hide the device detail tab while no device is open | low | Tab always shown; it displays a hint text until a device is opened. |
| G14 | Own HTTP routes in the uikit server (plain GET/JSON beside the UI) | REST API `/api/v1/*` (token, for scripts/monitoring) and unauthenticated `/healthz`; together with G7 the reason Flask cannot be removed | medium | Flask keeps serving API, healthz and export. |
