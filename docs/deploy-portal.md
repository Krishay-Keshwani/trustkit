# Deploying the trust portal

## Current deployment: local only (default)

Client portals run **locally on the analyst's machine** for now. There is no container, no tunnel and no hosted component, and the portal is **not reachable from the internet**. That also means the public trust center (`/`) is only visible on that machine (for screen-sharing or a local review), not published to customers or vendors; vendor questionnaires, auditor access and trust-center download requests are served to whoever can reach `127.0.0.1`, i.e. the analyst. Remote people therefore cannot sign in yet; share exports instead (`trust export ...`, or the auditor evidence pack generated locally).

```
# once per client
trust portal user add <slug> admin@yourco.example --role admin      # first login enrols TOTP
# run it
trust portal serve <slug>                                           # http://127.0.0.1:8800
```

* The default bind is `127.0.0.1`. `--host localhost` / `::1` are accepted too. Any other address, including `0.0.0.0`, is **refused** unless `--allow-remote` is passed; do not pass it in the local deployment.
* Local development over plain http: put `cookie_secure: false` in `<client>/portal/config.yaml` (only honoured on loopback; the server refuses it with `--allow-remote`). Modern browsers treat `http://localhost` as a secure context, so this works for normal use.
* One portal process per client (`TRUST_HOME` is shared, the slug selects the client); run a second one on another `--port` for a second client, never mixing data.
* Mail is written to `<client>/portal/outbox/*.eml` (default mailer); open the file to read a sign-in code. Configure SMTP only if you want real mail.
* Data stays in the client's git repo and `<client>/portal/app.db` (git-ignored). Back up the whole client directory with your normal encrypted backup; run `trust portal audit-export <slug>` regularly so audit-log rows land in the evidence store.
* The ingest and status APIs work locally too (`http://127.0.0.1:8800/api/...`), for example for an endpoint agent running on the same machine.

---

## Future: hosted deployment (not in use)

> **Not in use.** Everything below is kept for a later decision to host portals. Do not deploy it, publish ports or start `cloudflared` for current clients. Binding the container to `0.0.0.0` needs `--allow-remote`, which the image sets for you.

Principles: **one client per deployment** (own container, own volume, own secrets), **no open inbound ports**, exposure only through an outbound **Cloudflare Tunnel**, secrets from the environment / secret store, **encrypted backups**. This repo ships the files; it does not deploy anything and nothing here runs `cloudflared` for you.

### Files

| File | Purpose |
|---|---|
| `Dockerfile` | multi-stage build with `uv sync --frozen --no-dev`; non-root user (uid 10001); read-only root filesystem friendly; healthcheck on `/login` |
| `deploy/docker-compose.example.yml` | portal on `127.0.0.1:8800`, optional `cloudflared` sidecar (profile `tunnel`), optional `backup` job (profile `backup`) |
| `deploy/backup.sh` | WAL-safe SQLite copy + tar + `age` encryption to a public recipient |

### 1. Prepare the client data volume

The volume mounted at `/data` is the client's `TRUST_HOME`: `/data/clients/<slug>/` holds the client git repo, evidence, datasets and `portal/`. Create it with the normal CLI (`trust client init <slug> ...`) on a trusted machine, then copy the repo into the volume, or init inside the container with `docker compose run --rm portal trust client init <slug> --name "..." --frameworks soc2-2017`.

Write `<client>/portal/config.yaml` (see `docs/portal.md`): `base_url` is the public https URL, `cookie_secure: true`, `client_ip_header: CF-Connecting-IP`, and the **names** of the env vars below.

### 2. Secrets: environment only

Keep one env file per client in your secret store or on the host with mode 0600, outside any git repo. Variable **names** used by the portal (values are never written to config, logs, images or compose files):

| Name | Used for |
|---|---|
| `PORTAL_SESSION_SECRET` | cookie signing key (long random string) |
| `TRUST_INGEST_SECRET` | HMAC key for `/api/ingest/...` (also configured in the endpoint agents) |
| `PORTAL_API_TOKEN` | bearer token for `/api/v1/status` |
| `PORTAL_OIDC_CLIENT_ID`, `PORTAL_OIDC_CLIENT_SECRET` | OIDC sign-in (optional) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | one-time-code and invitation mail |
| `TUNNEL_TOKEN` | tunnel sidecar only (cloudflared reads this exact name) |
| `BACKUP_AGE_RECIPIENT` | public `age` key for backups (not secret) |

The compose file takes the path of that env file from `PORTAL_ENV_FILE`.

### 3. Start the portal (loopback only)

```
PORTAL_ENV_FILE=/secure/acme.env docker compose -f deploy/docker-compose.example.yml up -d --build portal
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8800/login      # 200
```

The container listens on `0.0.0.0:8800` inside its own network; compose publishes it as `127.0.0.1:8800:8800` only. `trust portal serve` refuses a non-loopback bind unless `--allow-remote` is passed, which the image does because the port is never published beyond the host loopback. Do not change the mapping to `8800:8800`.

Create the first admin: `docker compose exec portal trust portal user add <slug> admin@yourco.example --role admin`. The first login enrols TOTP.

### 4. Exposure: Cloudflare Tunnel only

1. Create a tunnel in Cloudflare Zero Trust and add a public hostname pointing at `http://portal:8800` (the service name inside the compose network) or `http://127.0.0.1:8800` if the tunnel runs on the host.
2. Put the tunnel token in the env file as `TUNNEL_TOKEN` and start the sidecar with `--profile tunnel`.
3. Host firewall: **no inbound rules** for 80, 443 or 8800. Tunnels only make outbound connections. Do not expose SSH, database or cache ports; use the tunnel or a VPN for admin access.
4. In Cloudflare, add rate-limit and bot rules for `/login*` and `/request-access`, and optionally an Access policy in front of `/admin*` and `/auditor*`. `/api/ingest/*` is HMAC-protected and can stay public for endpoint agents.

### 5. Backups (encrypted)

Everything that matters is in the volume. The client git repo already carries evidence history, but `portal/app.db` (users, audit log) is not committed, so back up the whole client directory.

```
BACKUP_DIR=/srv/backups/acme PORTAL_ENV_FILE=/secure/acme.env \
  docker compose -f deploy/docker-compose.example.yml --profile backup run --rm backup
```

The job mounts the volume read-only, has no network (`network_mode: none`), copies SQLite with the online-backup API, and writes `<slug>-<UTC stamp>.tar.age`. Keep the `age` **private key offline**; ship the archives to off-site storage (versioned, access-logged). Restore: `age -d -i key.txt file.tar.age | tar -x -C /restore`, then run `trust evidence verify <slug>` (evidence chain check) and start the portal on the restored volume. Test a restore at least quarterly.

Run `trust portal audit-export <slug>` nightly (cron or a scheduled `docker compose exec`) so audit-log rows also land in the evidence store.

### 6. Operations checklist

* Image and `cloudflared` tags are pinned; rebuild and redeploy to patch (`uv.lock` pins Python dependencies).
* `docker compose logs portal` contains status codes, ids and sizes only. Do not enable debug or SQL logging.
* One compose project, volume and env file per client; never mount two clients into one container.
* Revoke leavers and expired auditors (`trust portal user revoke`); revocation takes effect on the next request.
* Rotate `PORTAL_SESSION_SECRET` (signs out everyone), `TRUST_INGEST_SECRET` (update agents too) and `PORTAL_API_TOKEN` on a schedule and after any suspected exposure.
