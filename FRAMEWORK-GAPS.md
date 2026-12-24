# Framework gaps (uikit) found by NetWatcher

uikit commit used: `8bf1c89`, 0.21.0 (gaps first reported against `29fd311`). Nothing here is rebuilt
inside NetWatcher; each gap lists the interim workaround.

**Still open: G6 (several devices at once only), G16, G18.** None blocks anything; all are low.

Closed upstream and used from `8bf1c89` since v1.15.0: G8 (`app.link(device=…)` and the event
`uikit.link`, also behind the links in Gotify messages). Also used, no gap of ours: `App(icon=…)` for
the browser tab and `label` on tables and the chart. The login page has no icon link, so browsers log a
blocked `/favicon.ico` (CSP) there; cosmetic.

Used from `0aa22df` since v1.14.0, no gap of ours: `start_run`/`cancel_run` (scan progress and cancel),
column `edit` with `on_edit` (name, notes, known; the single-row half of G6), column `on_click` (IPv4
opens the detail), table `view` with `keep` (columns, widths, sort and language survive a restart).

Closed with uikit `me.` (package E1, `da3d3cd`) and used since v1.13.0: G2. Search, filters, sort,
columns, tab, device detail and the user form live under `me.*` per user; tiles, tag and vendor
lists and the configuration stay shared. Only `me.view` is persisted (since v1.14.0). Accepted: the entry "All" in the
shared tag list stays in the start language, and a detail another user has open is not refreshed
when someone saves the same device.

Closed upstream in `560d81f` (R3.44) and used since v1.12.0: G17 (`variant` on `stat`; Offline and
Duplicate IPs through `{dev.tone.*}`, coloured only while > 0). Also used from package E1
(`da3d3cd`), no gap of ours: per-user `me.` state for the UI language (`me.view.lang`), because
`set_lang` inside a handler now switches only the caller. Package E1 also sends `notify` and
`refresh_rows` inside a handler to the caller only; accepted (see README).

Closed upstream in `deb9fe6` (package C) and used: G15 (`title` on `column` makes a card; each
configuration topic is one). Also used from package C, no gap of ours: `secret` inputs for all
tokens, passwords and keys (typed text never enters the shared state; before, it sat there until
*Save*).

Closed upstream in `a626201` (package B) and used since v1.11.0: G7 (`download(data, name, mime)`,
export CSV/JSON of the current filter) and G14 (`route(path, methods, public)`, REST API and
`/healthz` on the UI port 5001). Flask, gunicorn, `netwatcher-web.service` and port 5000 are removed.

Closed upstream in `900f8ea`/`fd5c381`: G4 (column `visible`), G5 (column `badges`), G9 (chart
`stepped`, `y_labels`), G10 (input `suggestions`), G11 (`stat` tile). All five are used by the device views.

Closed upstream in `540df24` (login option) and used since the switch: G1 (`users=` with
`ui-users.json` next to the DB, logout button, `{uikit.user}`) and G3 (`tls=` with `ui.crt`/`ui.key`,
self-signed by `install.sh`). The Flask login, its pages and the `/ui` token gate are removed.

Closed upstream in `bc41a68` and used: G12 (`stat` `active`, marks the tile of the filter in use) and
G13 (`visible`/`enabled` on a `tab`, detail tab only while a device is open). Web renderer only; the
native program ignores both, which does not matter for this web pilot.

| # | Missing | Needed for | Urgency | Workaround for now |
|---|---|---|---|---|
| G1 | ~~Per-user login, logout and token revocation in the uikit process~~ | Access control on the LAN | closed | Used: uikit login option. |
| G2 | ~~Separate state per browser/user (state is shared by all tabs)~~ | Two users filtering or selecting at the same time saw each other's search, selection and tab | closed | Used since v1.13.0, see above. |
| G3 | ~~TLS for the uikit server~~ | Passwords and data on the LAN | closed | Used: `tls=` with the certificate next to the DB. |
| G4 | ~~Column chooser for tables~~ | Device list | closed | Used. |
| G5 | ~~Cell colour / badges per cell~~ | Device list status and tags | closed | Used. |
| G6 | Changing several rows at once: select multiple rows and hand their keys to one event (editing a single cell is solved, used since v1.14.0) | Device list: mark several devices known, set a tag on all of them | low | One device at a time: name, notes and known directly in the list, tags in the detail view. |
| G7 | ~~File download / export from an event (handler returns bytes + file name + MIME type, browser saves it)~~ | Device export CSV/JSON of the current filter | closed | Used since v1.11.0: buttons "Export CSV"/"Export JSON" in the filter row call `app.download`. |
| G8 | ~~Deep link to a view/record (URL per device)~~ | Bookmarks to a device; links from Gotify messages | closed | Used since v1.15.0: `/?device=<id>`. |
| G9 | ~~Step line and custom Y-axis labels in `chart`~~ | Device history | closed | Used. |
| G10 | ~~Autocomplete input~~ | Vendor filter | closed | Used. |
| G11 | ~~Clickable stat tiles~~ | Device list statistic filters | closed | Used. |
| G12 | ~~Active/selected marker for `stat` tiles~~ | Show which statistic filter is active | closed | Used since `bc41a68`: `active` with `{path: dev.filter, eq: …}` per tile ("All" when no filter). |
| G13 | ~~`visible`/`enabled` for a `tab`~~ | Hide the device detail tab while no device is open | closed | Used since `bc41a68`: detail tab `visible: {det.id}`; the hint text is gone. |
| G14 | ~~Own HTTP routes in the uikit server (plain GET/JSON beside the UI, with their own auth: none or a bearer token)~~ | REST API `/api/v1/*` (token, for scripts/monitoring) and unauthenticated `/healthz` | closed | Used since v1.11.0: `/api/v1/*` (token check in NetWatcher) and `/healthz` as `public` routes; Flask and gunicorn removed. |
| G15 | ~~Group/card element: title plus visible frame or background around a set of fields (fieldset)~~ | Configuration view: separate the topics (scan, integrations, notifications, web & API, history, users) visually | closed | Used since `deb9fe6`: each topic is a `column` with `title` (card). |
| G16 | Path placeholders in `route` (e.g. `/api/v1/devices/<id>`, handler gets the value) | REST-style device URLs as the old Flask API had (`/api/v1/devices/<id>`, `/api/v1/history/<id>`) | low | Query parameters: `/api/v1/device?id=N`, `/api/v1/history?device_id=N`. API clients had to change their URLs once. |
| G17 | ~~Colour for `stat` tiles~~ | Tile colours as in the old UI | closed | Used since v1.12.0, see above. Original request: |
| | Colour for `stat` tiles: `variant` with the badge values (`neutral`, `primary`, `success`, `warning`, `danger`), a `{path}` allowed so the application decides (e.g. red only while the count is > 0). Border and number in that colour; an `active` tile gets a light background tint of its own colour instead of the fixed primary border. | Device statistic tiles as in the old UI: Known green, Unknown yellow, Offline red and Duplicate IPs yellow (both only when > 0), New blue (primary, uikit has no info colour), All neutral | low | Tiles stay grey; only the active one is marked. No own CSS. |
| G18 | Bug, not a missing feature: `inner(ctl)` in `web/uikit.js` sometimes throws `TypeError: can't access property "querySelector", ctl.shadowRoot is null`. Seen in the Firefox console with uikit `0aa22df` (v1.14.0), not in the test runs with `8bf1c89`, where the code is still the same. Cause not proven; probably the component is not upgraded yet or already removed when `inner` runs. Callers: `linkError` and the `suggestions` field | Clean console; per the code only the screen reader attributes of the field concerned (error text, suggestion list) are missing then | low | None needed, input and saving work. |
