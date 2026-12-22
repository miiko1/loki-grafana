# loki-grafana

Self-hosted web analytics for the Caddy fleet: Grafana Alloy tails the systemd
journal (Caddy runs with the docker journald log driver, tag `caddy` /
`SYSLOG_IDENTIFIER=caddy`), parses Caddy's JSON access logs, enriches them with
GeoIP, and ships them to Loki (365-day retention). Grafana serves six
provisioned dashboards.

- **Public URL**: `https://grafana.miikonet.net` — Caddy on the Docker host
  (192.168.1.50) reverse-proxies to `http://192.168.1.50:3003` (host port
  3003; 3002 is Dockhand). Login-only auth (sign-up disabled).
- **Deployment**: Dockhand git stack `loki-grafana` (Prod env) on 192.168.1.50.
- **GeoIP**: GeoLite2-City.mmdb bind-mounted from `/opt/geoip` on the host —
  sourced from the P3TERX mirror (no MaxMind account/key needed); refresh it
  manually now and then.

## Stack

| Service | Image | Ports | Notes |
|---|---|---|---|
| loki | `grafana/loki:3.7.11` | `127.0.0.1:3100` | TSDB index, filesystem chunks, 365d retention (`retention_period: 8760h`), compactor enabled |
| grafana | `grafana/grafana:12.4.17` | `3003:3000` | admin pw via `GRAFANA_ADMIN_PASSWORD` (Dockhand env store), sign-up off, analytics off |
| alloy | `grafana/alloy:v1.23.0` | — (UI on 127.0.0.1:12345, not published) | root; mounts journald socket + `/var/log/journal` + GeoIP DB |

## Architecture

```
Caddy container ──journald log driver (tag caddy)──> systemd journal (/var/log/journal)
                                                           │ tail (SYSLOG_IDENTIFIER=caddy)
                                                           v
                                                      alloy (parse + geoip + drop app logs)
                                                           │ push
                                                           v
                                            loki :3100 (filesystem TSDB, 365d)
                                                           ^
grafana.miikonet.net ──> Caddy ──> 192.168.1.50:3003 ──> grafana (provisioned ds uid=loki)
```

Volumes: `loki_data` (`/loki`), `grafana_data` (`/var/lib/grafana`),
`alloy_data` (Alloy's internal state). Config is all bind-mounted read-only
from `config/` in this repo.

### Labels (index) vs query-time extraction

Indexed (stream) labels: `job="caddy"`, `host`, `method`, `remote_ip`, `status`,
plus the five `geoip_*` labels from `stage.geoip` (country code/name, city,
lat/lon). `uri`, `user_agent`, `bytes_sent`, `duration` stay in the raw JSON
line and are extracted in LogQL — `| json uri="request.uri"` for URIs, a regexp
for the User-Agent header (Caddy logs it as an array). Keeps stream cardinality
sane.

Caddy lifecycle/app logs sharing the `caddy` journal identifier are dropped by
two anchored `stage.drop` rules (exact logger enum + a msg regex for
logger-less lines) — see comments in `config/alloy.alloy`.

## Prerequisites

- Docker Engine + Compose v2 on the host.
- Caddy running with the **docker journald log driver** and `tag: caddy`
  (journal entries carry `SYSLOG_IDENTIFIER=caddy`), with journald persistence enabled
  (`Storage=persistent`, so `/var/log/journal` exists).
- `/opt/geoip/GeoLite2-City.mmdb` present on the host (P3TERX GitHub mirror;
  no MaxMind key). Private/LAN IPs resolve to no country record, so they get no
  geoip labels and are excluded by the `geoip_country_code!=""` filter in the
  geo queries.
- Reverse proxy for Grafana (`grafana.miikonet.net` → `192.168.1.50:3003`);
  Caddy's bridge network reaches the published port via the host LAN IP, not
  `127.0.0.1` from inside its container network.

## Setup from scratch

### Directory layout

```
loki-grafana/
├── compose.yaml
├── .env.example
└── config/
    ├── alloy.alloy                      # journal tail → parse → geoip → loki
    ├── loki.yaml                        # single-binary, filesystem, TSDB, 365d
    └── grafana/
        ├── provisioning/datasources/loki.yaml   # ds uid=loki (dashboards depend on it)
        ├── provisioning/dashboards/caddy-analytics.yaml
        └── dashboards/*.json            # 6 dashboards, uids caddy-*
```

### Configure .env

| Variable | Purpose | Generate with |
|---|---|---|
| `GRAFANA_ADMIN_PASSWORD` | Grafana admin password | `openssl rand -base64 24` |

In production the value lives in the Dockhand env store (materialized as
`.env.dockhand` in the stack dir); locally put it in `.env` next to
`compose.yaml` (gitignored).

### compose.yaml

```yaml
name: loki-grafana

services:
  loki:
    image: grafana/loki:3.7.11
    command: -config.file=/etc/loki/loki.yaml
    volumes:
      - ./config/loki.yaml:/etc/loki/loki.yaml:ro
      - loki_data:/loki
    ports:
      - "127.0.0.1:3100:3100"
    restart: unless-stopped
    healthcheck:
      # distroless image: no shell/wget; binary check is the only option.
      test: ["CMD", "/usr/bin/loki", "-version"]
      interval: 30s
      timeout: 5s
      retries: 5
      start_period: 15s
    logging:
      driver: json-file
      options: {max-size: "10m", max-file: "3"}

  grafana:
    image: grafana/grafana:12.4.17
    depends_on:
      loki:
        condition: service_healthy
    environment:
      GF_SECURITY_ADMIN_USER: admin
      GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_ADMIN_PASSWORD}
      GF_USERS_ALLOW_SIGN_UP: "false"
      GF_ANALYTICS_REPORTING_ENABLED: "false"
      GF_ANALYTICS_CHECK_FOR_UPDATES: "false"
      GF_ANALYTICS_FEEDBACK_LINKS_ENABLED: "false"
    volumes:
      - grafana_data:/var/lib/grafana
      - ./config/grafana/provisioning:/etc/grafana/provisioning:ro
      - ./config/grafana/dashboards:/var/lib/grafana/dashboards:ro
    ports:
      - "3003:3000"
    restart: unless-stopped
    healthcheck:
      test: ["CMD-SHELL", "wget -q --spider http://localhost:3000/api/health || exit 1"]
      interval: 30s
      timeout: 5s
      retries: 5
      start_period: 30s
    logging:
      driver: json-file
      options: {max-size: "10m", max-file: "3"}

  alloy:
    image: grafana/alloy:v1.23.0
    command: run --server.http.listen-addr=127.0.0.1:12345 --storage.path=/var/lib/alloy/data /etc/alloy/config.alloy
    user: root
    volumes:
      - ./config/alloy.alloy:/etc/alloy/config.alloy:ro
      - /run/systemd/journal/socket:/run/systemd/journal/socket
      - /var/log/journal:/var/log/journal:ro
      - /opt/geoip/GeoLite2-City.mmdb:/geoip/GeoLite2-City.mmdb:ro
      - alloy_data:/var/lib/alloy/data
    depends_on:
      loki:
        condition: service_healthy
    restart: unless-stopped
    healthcheck:
      # no wget/curl in image; binary liveness check
      test: ["CMD", "/usr/bin/alloy", "--version"]
      interval: 30s
      timeout: 5s
      retries: 5
      start_period: 15s
    logging:
      driver: json-file
      options: {max-size: "10m", max-file: "3"}

volumes:
  loki_data:
  grafana_data:
  alloy_data:
```

### Validate and start

```bash
docker compose config          # sanity-check interpolation
docker compose up -d
docker compose ps              # all three healthy
```

## Usage

- **Grafana UI**: `https://grafana.miikonet.net` — log in as `admin`
  (password from the env store / Proton Pass). Service account
  `opencode-agent` (Admin role) exists for API access; its token is stored in
  Proton Pass.
- **Dashboards** (folder "Caddy Analytics", provisioned — don't edit in the UI,
  edit the JSON here): Traffic Overview (`caddy-traffic-overview`), Unique
  Visitors (`caddy-unique-visitors`), Top Talkers (`caddy-top-talkers`), Errors
  (`caddy-errors`), Bots & Clients (`caddy-bots`), Geo — Visitor Origins
  (`caddy-geo`).
- **Loki API** (host-local only, port bound to 127.0.0.1):

```bash
curl -s 'http://127.0.0.1:3100/loki/api/v1/labels'
curl -sG 'http://127.0.0.1:3100/loki/api/v1/query_range' \
  --data-urlencode 'query=sum by (geoip_country_name) (count_over_time({job="caddy"}[1h]))' \
  --data-urlencode "start=$(date -d '24 hours ago' +%s)000000000" \
  --data-urlencode "end=$(date +%s)000000000"
```

- **Grafana API** (via the service-account token):

```bash
curl -s -H "Authorization: Bearer <gf-sa-token>" \
  https://grafana.miikonet.net/api/dashboards/uid/caddy-traffic-overview | jq .meta
```

## Healthchecks & troubleshooting

- Loki and Alloy images are distroless-ish (no shell/curl); the healthchecks are
  binary `--version` probes — `healthy` there means "binary exists", so trust
  `docker compose logs` for real readiness.
- **No data in dashboards**: check the chain end-to-end —
  `journalctl -t caddy -n 5` (is Caddy still tagging?), `docker logs
  loki-grafana-alloy-1` (Alloy tail errors), Loki `/ready`.
- **Alloy ingests nothing after host changes**: the journal receiver **requires**
  `path = "/var/log/journal"` in `config/alloy.alloy`; default discovery
  silently reads nothing.
- **App-log noise appears as host-less streams**: Caddy added a new logger name.
  The drop rules use an exact anchored enum (RE2 has no negative lookahead) —
  add the new name to the `stage.drop` expression.
- **A bare-host Caddy site stops appearing**: the Caddy bare-host matcher must
  be enumerated explicitly (`*.example.net` does not match the apex; a
  wildcard needs 1+ labels).
- **Caddy config edited but not picked up**: the Caddyfile is a bind mount and
  `sed -i` swaps the inode — edit in place (`tee`) and `docker restart
  caddy-caddy-1`, then verify from inside the container.
- **Grafana datasource missing**: dashboards reference datasource uid `loki`;
  the provisioning file must load before dashboards (it does by convention —
  check `docker logs loki-grafana-grafana-1` for provisioning errors).

## Operations

- **Deploy**: Dockhand git stack (Prod). Deploying copies the repo from
  `git-repos/` into the stack dir and restarts changed services — config edits
  belong in this repo, not in the stack dir.
- **Upgrades**: bump the pinned tags (`loki`, `grafana`, `alloy`) and redeploy.
  Loki TSDB schema v13 migrates automatically; Grafana migrates its SQLite DB.
- **Backups**: `loki_data` (365d of logs — usually disposable), `grafana_data`
  (dashboards are in git; only the admin user/SA tokens live only here).
- **GeoIP refresh**: replace `/opt/geoip/GeoLite2-City.mmdb` on the host from
  the P3TERX mirror; no container restart needed (Alloy re-reads on change is
  not guaranteed — restart alloy to be safe).
- **Retention**: `limits_config.retention_period: 8760h` + compactor
  (`retention_enabled: true`) in `config/loki.yaml`.
- **CrowdSec overlap**: the same journal source feeds CrowdSec on the host;
  this stack is read-only on the journal and doesn't interfere.