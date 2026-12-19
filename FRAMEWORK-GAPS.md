# Framework gaps (uikit) found by NetWatcher

uikit commit used: `fd5c381` (gaps first reported against `29fd311`). Nothing here is rebuilt
inside NetWatcher; each gap lists the interim workaround.

Closed upstream in `900f8ea`/`fd5c381`: G4 (column `visible`), G5 (column `badges`), G9 (chart
`stepped`, `y_labels`), G10 (input `suggestions`), G11 (`stat` tile). They stay listed for history.

| # | Missing | Needed for | Urgency | Workaround for now |
|---|---|---|---|---|
| G1 | Per-user login, logout and token revocation in the uikit process | Access control on the LAN; today one token per process start, logout in Flask does not revoke it | medium | Flask login stays the gate: `/ui` (login required) reads the token file (0600) and redirects with `#token=`. Restarting `netwatcher ui` revokes all access. |
| G2 | Separate state per browser/user (state is shared by all tabs) | Two users filtering or selecting at the same time see each other's search, selection and tab | medium | Accept for a single-admin tool; keep shared paths few (search, selection). |
| G3 | TLS for the uikit server | Token and data are readable on the LAN without TLS | medium | LAN only, as decided; a reverse proxy would have to be clarified before it is built. |
| G4 | Column chooser for tables | Device list: user picks visible columns (old UI has it) | low | Fixed column set in the template. |
| G5 | Cell colour / badges per cell (status, tags) | Device list: online/offline, new, duplicate IP, tags as badges | medium | Plain text values (e.g. "online", "⚠"). |
| G6 | Inline editing of several rows (bulk edit) | Device list: mark several devices known, set tags | low | Edit one device at a time in the detail view. |
| G7 | File download / export from an event | Device export CSV/JSON | low | `richtext` link to the Flask `/export` route (login cookie of Flask applies). |
| G8 | Deep link to a view/record (URL per device) | Bookmarks, links from Gotify/MQTT messages to a device | low | Links keep pointing to the old Flask detail page until removal. |
| G9 | Step line and custom Y-axis labels in `chart` | Device history (online/offline over time) | low | Line chart with 0/1 values. |
| G10 | Autocomplete input (suggestion list) | Vendor filter in device list | low | `select` bound to the vendor list. |
| G11 | Clickable stat tiles / cards | Device list statistic filters (all, known, unknown, offline, new, duplicate IPs) | low | Buttons showing the counts. |
