# Framework gaps (uikit) found by NetWatcher

uikit commit used: `5071b2f` (gaps first reported against `29fd311`). Nothing here is rebuilt
inside NetWatcher; each gap lists the interim workaround.

**Still open: G2, G6, G8, G15.** None blocks anything; all are low or medium.

Closed upstream in `a626201` (package B), **not used yet**: G7 (`download(data, name, mime)`) and
G14 (`route(path, methods, public)`). With both, Flask/gunicorn and port 5000 can go and the export
can come back; that is a separate change (API moves to the UI port, `install.sh` and units change).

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
| G2 | Separate state per browser/user (state is shared by all tabs) | Two users filtering or selecting at the same time see each other's search, selection and tab. More relevant now that several named users can log in. | medium | Accept for a small admin team; keep shared paths few (search, selection). |
| G3 | ~~TLS for the uikit server~~ | Passwords and data on the LAN | closed | Used: `tls=` with the certificate next to the DB. |
| G4 | ~~Column chooser for tables~~ | Device list | closed | Used. |
| G5 | ~~Cell colour / badges per cell~~ | Device list status and tags | closed | Used. |
| G6 | Inline editing of several rows (bulk edit) | Device list: mark several devices known, set tags | low | Edit one device at a time in the detail view. |
| G7 | ~~File download / export from an event (handler returns bytes + file name + MIME type, browser saves it)~~ | Device export CSV/JSON of the current filter | closed (not used yet) | **Export removed from the UI** (the Flask `/export` route hung on the Flask login, which is gone). JSON: REST API `GET /api/v1/devices` with API token (filters `q`, `vendor`, `tag`, `known`; `page_size` up to 1000). CSV: not available. |
| G8 | Deep link to a view/record (URL per device) | Bookmarks to a device; links from Gotify/MQTT messages (none today) | low | None: the old Flask detail URLs `/devices/<id>` are gone; open the device from the list. |
| G9 | ~~Step line and custom Y-axis labels in `chart`~~ | Device history | closed | Used. |
| G10 | ~~Autocomplete input~~ | Vendor filter | closed | Used. |
| G11 | ~~Clickable stat tiles~~ | Device list statistic filters | closed | Used. |
| G12 | ~~Active/selected marker for `stat` tiles~~ | Show which statistic filter is active | closed | Used since `bc41a68`: `active` with `{path: dev.filter, eq: …}` per tile ("All" when no filter). |
| G13 | ~~`visible`/`enabled` for a `tab`~~ | Hide the device detail tab while no device is open | closed | Used since `bc41a68`: detail tab `visible: {det.id}`; the hint text is gone. |
| G14 | ~~Own HTTP routes in the uikit server (plain GET/JSON beside the UI, with their own auth: none or a bearer token)~~ | REST API `/api/v1/*` (token, for scripts/monitoring) and unauthenticated `/healthz` | closed (not used yet) | Flask stays as a second service on port 5000 with API and healthz only (no pages, no login). With G7 and G14 closed, Flask and gunicorn can be removed. |
| G15 | Group/card element: title plus visible frame or background around a set of fields (fieldset) | Configuration view: separate the topics (scan, integrations, notifications, web & API, history, users) visually | low | Each topic is a `column` with a `heading` text; topics are separated by `gap: "l"` only, no frame. |
