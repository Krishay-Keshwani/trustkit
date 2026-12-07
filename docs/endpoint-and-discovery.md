# Endpoint posture, SaaS/AI discovery and the AI systems register

Everything here is **read-only** toward client systems and produces *readiness* evidence, not an audit opinion.

## 1. Endpoint agents (`agents/endpoint/`)

| Script | Platforms | Needs |
|---|---|---|
| `trust-endpoint.ps1` | Windows, PowerShell 5.1+ | no admin required; BitLocker detail is richer when elevated |
| `trust-endpoint.sh` | macOS, Linux (bash) | no root required; `ufw`/`nft`/`fdesetup` are more complete as root |

Both only read state. They never change OS settings, services, registry values or files.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File agents/endpoint/trust-endpoint.ps1 -Email alice@example.com
```
```sh
sh agents/endpoint/trust-endpoint.sh --email alice@example.com        # add --pretty for indented JSON
```

Output is one JSON object matching the `devices` dataset contract:

```json
{"device_id":"<sha256>","email":"alice@example.com","os":"windows","os_version":"10.0.26300",
 "encrypted":null,"screen_lock":false,"antimalware":true,"firewall":true,"auto_update":true,
 "last_seen":"2026-12-07T19:41:53Z"}
```

Rules every posture value follows: `true`, `false`, or `null` meaning **unknown**. Nothing is guessed to be true. `device_id` is a SHA-256 of the machine GUID (Windows `MachineGuid`, macOS `IOPlatformUUID`, Linux `/etc/machine-id`) with a fixed prefix; raw serials and GUIDs are never emitted. `email` comes from `-Email`/`--email` or env `TRUST_ENDPOINT_EMAIL`, and the ingest step pseudonymises it into `person_id`.

### What each probe checks

| Field | Windows | macOS | Linux |
|---|---|---|---|
| `encrypted` | `Get-BitLockerVolume`, else CIM `Win32_EncryptableVolume`, else the shell BitLocker property; none usable -> `null` | `fdesetup status` | `lsblk` shows a `crypt` layer under `/` (false if no crypt device at all) |
| `antimalware` | `Get-MpComputerStatus` (antivirus + real-time on), else SecurityCenter2 `AntiVirusProduct` enabled bit | presence of the XProtect bundle (only an existence signal; `null` if absent) | ClamAV or a known EDR service is active; `false` if none; `null` without systemd |
| `firewall` | all profiles enabled (`Get-NetFirewallProfile`, registry fallback) | `socketfilterfw --getglobalstate` | `ufw status`, `firewall-cmd --state`, firewalld/ufw/nftables service, nft input hook |
| `screen_lock` | secure screen saver with timeout <= 900 s (user or policy), or `InactivityTimeoutSecs` <= 900; `false` if configured otherwise; `null` if nothing is configured | `askForPassword` plus `idleTime` <= 900 | `gsettings` `lock-enabled` with `idle-delay` in 1..900 s; `null` without GNOME |
| `auto_update` | Windows Update policy/service not disabled | `softwareupdate --schedule` | unattended-upgrades / dnf-automatic enabled |

Limits to be aware of: a screen lock enforced only by MDM profiles or power settings is reported as `false` or `null` by the Windows probe; the XProtect check cannot tell if protection is current; probes that need elevation return `null` when unprivileged. Treat `null` as "not evidenced", not as a pass.

### Sending a report to the portal (optional)

`-PostUrl` / `--post-url` POSTs the record as a **JSON list** to `/api/ingest/endpoint-agent/devices` (appended when the URL has no `/api/ingest/` path). The body is signed:

```
X-Trust-Signature: sha256=<hex HMAC-SHA256 of the raw request body>
```

The key comes from env `TRUST_INGEST_SECRET`. The agent refuses to send unsigned, refuses plain http (except localhost) and refuses URLs with a query string. It prints only the status code and body size. The shell version passes the HMAC key to `openssl` on its command line, which a local user on a shared host could see for milliseconds; run it as the device owner or root. The signature scheme was verified against a local listener: the HMAC recomputed over the received bytes matched the header.

## 2. `trust endpoint ingest <slug> <file.json>...`

Validates each record with `trustkit.endpoint.DeviceRecord` (strict: unknown fields rejected, posture values must be real booleans or null, `os` in windows/macos/linux, `device_id` 7-128 safe characters, `last_seen` ISO-8601), merges by `device_id` with the previous `endpoint-agent` snapshot (newest `last_seen` wins; an older report never overwrites a newer one; devices not in this batch are kept) and writes a **complete** snapshot via `write_snapshot(dataset="devices", source="endpoint-agent")`. Files may contain one object, a list, or JSON lines; UTF-16 files produced by PowerShell `>` redirection are accepted. Invalid records are printed (`INVALID file#n: field: reason`, never the value), valid ones are still ingested and the exit code is 1.

## 3. SaaS and AI discovery

Curated lists: `catalog/discovery/ai-vendors.yaml` (AI tools, with typical data risk) and `catalog/discovery/saas-vendors.yaml` (common SaaS with default data sensitivity). Matching is by normalised name/alias, then longest domain suffix. `trust_url` is filled only for a few well-known public trust pages and should be confirmed before it is cited.

```
trust discover <slug> [--csv export.csv --kind oauth|sso|expense --map app="App name" --map user="User"]
```

1. With `--csv`, the export is aggregated per app into a `vendors_discovered` snapshot (`source: discovery-<kind>`, evidence `oauth-grant`, `sso-app` or `expense`). Columns are auto-detected when `--map` is omitted (fields: `app`, `vendor`, `users`, `user`, `first_seen`). Individual users are counted (distinct) and not stored.
2. It reads the latest `apps`, `vendors_discovered` and `accounts` snapshots (any present).
3. It writes `vendors/proposed.yaml` and `ai-systems/proposed.yaml`. **Proposals only**: the vendor register and AI register are never modified, and apps already in `vendors/register.yaml` or `ai-systems/register.yaml` are skipped.

### Suggested vendor tier rule

Tier 1 = critical, 2 = important, 3 = standard. Base tier from default data sensitivity: **high -> 1, medium -> 2, low -> 3**. Products not in the curated list count as medium (tier 2) and carry `known: false` for manual review. **25 or more users** moves a vendor one tier up (never above 1). AI tools use their typical data risk as the sensitivity. The rule is written into every `proposed.yaml`; it is a starting suggestion, not a decision.

## 4. AI systems register

`<client>/ai-systems/register.yaml` (strict schema in `trustkit.aisystems`):

```yaml
systems:
  - id: support-bot            # lowercase kebab-case
    name: Support reply drafter
    vendor: Example AI Ltd
    model: example-model-1
    purpose: Draft replies to support tickets
    data_shared: [ticket text]
    personal_data: true
    risk_tier: limited         # minimal | limited | high | prohibited
    role: deployer             # provider | deployer
    approved_by: CTO
    approved_at: 2026-11-01
    review_due: 2027-05-01
    human_oversight: Agent reviews every draft before sending
```

Commands: `trust ai list <slug>`, `trust ai propose <slug>` (writes `ai-systems/proposed.yaml` from discovered apps), `trust ai validate <slug> [--evidence]`.

Validation findings: **ERROR** for `prohibited` tier, `high` tier without `human_oversight`, and overdue `review_due`; **WARN** for a missing `review_due`, missing approval (`approved_by` + `approved_at`) and `personal_data: true` with empty `data_shared`. Errors give exit code 1. `--evidence` stores the validated register (redacted) as **manual evidence for `AIG-100.M1`** only when there are no errors.

Control **AIG-100** "AI systems inventoried, risk-tiered and approved" lives in `catalog/controls/endpoint-ai.yaml` and is mapped through fragments to iso27001-2022 A.5.9, A.5.23 and soc2-2017 CC3.2. The risk tiers use EU AI Act vocabulary; the tier describes a use case and the register records a human decision.
