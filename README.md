# loki-grafana

Self-hosted web analytics for the Caddy fleet: Grafana Alloy tails the systemd
journal (docker journald log driver, tag `caddy`), parses Caddy's JSON access
logs, and ships them to Loki (365-day retention). Grafana serves five
provisioned dashboards.

## Stack

| Service  | Image                  | Port            | Notes                                  |
|----------|------------------------|-----------------|----------------------------------------|
| loki     | grafana/loki:3.7.11    | 127.0.0.1:3100  | TSDB index, filesystem storage, 365d   |
| grafana  | grafana/grafana:12.4.17| 3002:3000       | admin pw via `secrets/` docker secret  |
| alloy    | grafana/alloy:v1.23.0  | —               | root; mounts journal socket + /var/log/journal |

## Labels (index) vs query-time extraction

Indexed labels: `job="caddy"`, `host`, `method`, `remote_ip`, `status`.
`uri`, `user_agent`, `bytes_sent`, `duration` stay in the raw JSON line and are
extracted in LogQL — `| json uri="request.uri"` for URIs, a regexp for the
User-Agent header (Caddy logs it as an array). Keeps stream cardinality sane.

## Setup

1. `mkdir -p secrets && pwgen -s 24 > secrets/grafana_admin_password.txt`
2. `docker compose up -d`
3. Grafana: `http://<host>:3002` — admin / password from the secrets file.
   Dashboards are provisioned under the "Caddy Analytics" folder.

## Requirements on the host

- Caddy container logging to journald with `tag: caddy` (SYSLOG_IDENTIFIER=caddy).
- Alloy mounts `/run/systemd/journal/socket` and `/var/log/journal`.
- `max_age = "720h"` in `config/alloy.alloy` controls backfill depth on
  restart (bounded by journald retention).

## Production (.21)

Deployed as a dockhand git stack. Grafana is fronted by Caddy
(`grafana.miikonet.net` → 127.0.0.1:3002, internal DNS); change the compose
ports binding to `127.0.0.1:3002:3000` there.