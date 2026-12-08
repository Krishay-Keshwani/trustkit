# Connectors

Declarative, **read-only** HTTP connectors (`catalog/connectors/<id>.yaml`, model `trustkit.models.ConnectorSpec`). Each one turns a vendor
API into the normalised datasets of `docs/CONTRACTS.md`; `trust dataset sync <client>` pulls them, pseudonymises emails and stores a snapshot
as evidence. 26 connectors ship; **every one is fixture-tested and none is live-verified yet** (`catalog/connectors/VERIFIED.md` is
empty on purpose: a row is added only after a run against a real tenant).

## How to use
1. `program.yaml` -> `integrations: {<connector id>: {secret_env: ACME_OKTA_TOKEN, settings: {domain: acme.okta.com}}}`. Settings are the
   names in the *settings* column; the secret is read from the named environment variable and is only ever sent in a header (never in a URL,
   log, snapshot or evidence file).
2. Auth styles: *Bearer token* (`Authorization: Bearer <secret>`), *header* (custom header and prefix), *HTTP basic* (the secret is the full
   `user:password` pair, e.g. `<api-key>:x`).
3. `trust dataset sync <client>`; `trust connector list` shows the catalog.

## Mapping conventions
* Fields not offered by the vendor are emitted as `null` (every contract column is always present, so SQL checks can reference it). A SQL
  check treats `null` as *unknown*, never as a failure, unless its title says otherwise (see `docs/sqlchecks.md`).
* `system`, `source` and `provider` are constants (`source` = connector id). `person_id` is `HMAC(salt, lower(email))` when the vendor exposes an
  email, otherwise null. Logins that are email addresses are deliberately **not** mapped to `username` (that would defeat pseudonymisation).
* Statuses are normalised with JMESPath boolean maps in the connector file: people `active|terminated|leave`, accounts
  `active|suspended|deprovisioned`, findings `open|closed`, bgv `clear|consider|pending`, devices `os` in `windows|macos|linux` (other OSes
  -> null). Where the vendor vocabulary is richer, the mapping is written in the file's header comment.
* Pagination: `link_header`, `next_url`, `cursor` (incl. GraphQL variables) and `page` are used where the API supports them; offset-style
  APIs are read for their first page only (see core change requests).

## Catalog
| id | category | datasets | auth | settings | vendor docs | fixture-tested |
|---|---|---|---|---|---|---|
| `springverify` | bgv | bgv | Bearer token | - | [docs](https://support.springworks.in/portal/en/kb/articles/springverify-bgv-api-integration-guide) | yes |
| `azure-devops` | code | repos, changes | HTTP basic (secret = `user:password`) | organization | [docs](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-requests/get-pull-requests-by-project) | yes |
| `bitbucket` | code | accounts, repos | Bearer token | workspace | [docs](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-workspaces/#api-workspaces-workspace-permissions-get) | yes |
| `github` | code | accounts, repos, changes | Bearer token | org | [docs](https://docs.github.com/en/graphql/reference/objects#organizationmemberedge) | yes |
| `gitlab` | code | accounts, repos, changes | header `PRIVATE-TOKEN` | group_id | [docs](https://docs.gitlab.com/ee/api/members.html#list-all-members-of-a-group-or-project-including-inherited-and-invited-members) | yes |
| `slack` | communication | accounts | Bearer token | - | [docs](https://api.slack.com/methods/users.list) | yes |
| `bamboohr` | hris | people | HTTP basic (secret = `user:password`) | subdomain, report_id | [docs](https://documentation.bamboohr.com/reference/request-custom-report) | yes |
| `hibob` | hris | people | HTTP basic (secret = `user:password`) | - | [docs](https://apidocs.hibob.com/reference/get_people) | yes |
| `keka` | hris | people | Bearer token | company | [docs](https://developers.keka.com/reference/getemployees) | yes |
| `rippling` | hris | people | Bearer token | - | [docs](https://developer.rippling.com/documentation/rippling-api/api-reference/employees/get-employees-include-terminated) | yes |
| `zoho-people` | hris | people | header `Authorization` (prefix `Zoho-oauthtoken `) | - | [docs](https://www.zoho.com/people/api/bulk-records.html) | yes |
| `atlassian` | identity | accounts | Bearer token | org_id | [docs](https://developer.atlassian.com/cloud/admin/organization/rest/api-group-users/#api-v1-orgs-orgid-users-get) | yes |
| `google-workspace` | identity | accounts | Bearer token | - | [docs](https://developers.google.com/admin-sdk/directory/reference/rest/v1/users/list) | yes |
| `jumpcloud` | identity | accounts, devices | header `x-api-key` | - | [docs](https://docs.jumpcloud.com/api/1.0/index.html#tag/Systemusers) | yes |
| `microsoft-entra` | identity | accounts | Bearer token | - | [docs](https://learn.microsoft.com/en-us/graph/api/user-list) | yes |
| `microsoft-entra-mfa` | identity | accounts | Bearer token | - | [docs](https://learn.microsoft.com/en-us/graph/api/authenticationmethodsroot-list-userregistrationdetails) | yes |
| `okta` | identity | accounts | header `Authorization` (prefix `SSWS `) | domain | [docs](https://developer.okta.com/docs/api/openapi/okta-management/management/tag/User/#tag/User/operation/listUsers) | yes |
| `knowbe4` | lms | training | Bearer token | region | [docs](https://developer.knowbe4.com/rest/reporting#tag/Training/paths/~1v1~1training~1enrollments/get) | yes |
| `jamf-pro` | mdm | devices | Bearer token | domain | [docs](https://developer.jamf.com/jamf-pro/reference/get_v1-computers-inventory) | yes |
| `kandji` | mdm | devices | Bearer token | subdomain | [docs](https://api-docs.kandji.io/#list-devices) | yes |
| `microsoft-intune` | mdm | devices | Bearer token | - | [docs](https://learn.microsoft.com/en-us/graph/api/intune-devices-manageddevice-list) | yes |
| `github-dependabot` | security | findings | Bearer token | org | [docs](https://docs.github.com/en/rest/dependabot/alerts#list-dependabot-alerts-for-an-organization) | yes |
| `snyk` | security | findings | header `Authorization` (prefix `token `) | org_id | [docs](https://docs.snyk.io/snyk-api/reference/issues#get-orgs-org_id-issues) | yes |
| `jira` | ticketing | incidents, changes | HTTP basic (secret = `user:password`) | domain | [docs](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/#api-rest-api-3-search-jql-get) | yes |
| `linear` | ticketing | accounts, incidents | header `Authorization` | - | [docs](https://linear.app/developers/graphql) | yes |
| `pagerduty` | ticketing | incidents | header `Authorization` (prefix `Token token=`) | - | [docs](https://developer.pagerduty.com/api-reference/9d0b4b12e36f9-list-incidents) | yes |

## Per-connector notes and known gaps
Copied from the header comment of each connector file (the file is the source of truth).

### `atlassian` - Atlassian Cloud organisation users (Admin API)
Needs an organisation API key (Bearer). MFA is enforced by the IdP/Atlassian Guard and is not in this payload (mfa null); no admin flag. account_status active->active, inactive->suspended, closed->deprovisioned. last_active may be a date or date-time (both ISO). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `azure-devops` - Azure DevOps (repositories, completed pull requests)
Secret env var holds '<any-name>:<PAT>' (HTTP basic, PAT as password; scope Code: Read). Branch policies live in /_apis/policy/configurations and are keyed by repository GUID + ref: not joinable to the repo list here -> protected/required_reviews null. Needs sub-requests. Both lists are offset/continuation paged ($skip / x-ms-continuationtoken header): only the first 100 PRs/repos are read -> core_change_request 'offset pagination' + 'continuation token from response header'. Accounts live on vssps.dev.azure.com (different base path): not shipped. Author/approvers use stable identity GUIDs (not emails) so self-approval can be compared; vote>=5 = approved. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `bamboohr` - BambooHR (saved report)
Secret env var holds '<api-key>:x' (HTTP basic, API key as username). The employee directory endpoint omits terminated staff, so the connector reads a SAVED report (id in settings.report_id) that must include: workEmail, status, hireDate, terminationDate, department, location, employmentHistoryStatus, supervisorEmail. Saved-report GET is read-only. Empty dates arrive as '0000-00-00' and map to null. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `bitbucket` - Bitbucket Cloud (workspace permissions, repositories)
Use a workspace/repository access token (Bearer). Members have no email in the API (person_id null) and no 2FA flag; branch restrictions are per repo (/repositories/{ws}/{repo}/branch-restrictions) -> protected stays null (core_change_request 'per-record sub-requests'). Pull-request approvals are per repo, so no changes dataset is shipped. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `github-dependabot` - GitHub Dependabot alerts (organisation)
Token needs security_events / Dependabot alerts read on the org. All states (open, fixed, dismissed, auto_dismissed) are read; anything not 'open' maps to closed. Alert numbers repeat per repo, so html_url is the finding id. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `github` - GitHub (org members, repos + default-branch protection, merged PRs)
GraphQL text cannot be templated with settings, so accounts reads the FIRST organization of the token's user (viewer.organizations(first:1)) and repos reads repositories owned by ANY org the user belongs to -> core_change_request 'template settings into graphql'. Use a token (fine-grained PAT / app user) that is member of exactly the target org. hasTwoFactorEnabled and role need org-owner scope. accounts: node.email is the profile's PUBLIC email (often null) so person_id is frequently null; GitHub logins do not join to HRIS without a SAML/SCIM identity map -> core_change_request 'per-record sub-requests' / identity mapping. repos: protected/required_reviews read classic branch-protection rules only; repository RULESETS are not visible -> may under-report. changes: search results carry no review data -> approvals/approvers stay null (sql.change.* checks treat null as unknown, not failing). Needs per-PR /pulls/{n}/reviews sub-requests. repo is the API repository_url. Search is capped at 1000 results. Settings: org (changes only). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `gitlab` - GitLab.com (group members, projects, merged MRs)
gitlab.com only: self-managed hosts need a copy of this file with their own base_url/host suffix. Self-managed admins can use /api/v4/users (is_admin, two_factor_enabled, email) which is richer -> not wired because the host is fixed here. Members carry no email (person_id null) and no 2FA flag; project list carries no branch-protection data; MR list carries no approvals -> protected/required_reviews/approvals stay null (needs per-project sub-requests: core_change_request 'per-record sub-requests'). is_admin = Owner access level (50). 'blocked'/'awaiting' members map to suspended. repo for changes is references.full ('group/project!iid'). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `google-workspace` - Google Workspace (Admin SDK Directory)
Auth is an OAuth2 access token with scope admin.directory.user.readonly obtained out-of-band (domain-wide delegation JWT exchange or gcloud) -> core_change_request 'OAuth token exchange'. The token is short-lived (1h); supply it fresh via the secret env var. lastLoginTime is 1970-01-01T00:00:00.000Z for users who never signed in (kept verbatim). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `hibob` - HiBob
Secret env var holds '<service-user-id>:<token>' (HTTP basic). The service user needs read permission on the Root, Work and Internal categories. Field paths (internal.lifecycleStatus, internal.terminationDate) are the least certain part: confirm on the first live run. Employees on leave are not distinguished (mapped active). The endpoint returns everyone in one response (no pagination). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `jamf-pro` - Jamf Pro (computer inventory)
Jamf bearer tokens come from POST /api/v1/auth/token (basic or OAuth client-credentials) and expire in 30 min: supply a fresh token via the secret env var -> core_change_request 'OAuth token exchange'. Query string is embedded in the path because the model cannot repeat the 'section' parameter; page-size=2000 with no pagination (page is 0-based) -> fleets >2000 computers are truncated ('offset pagination'). Self-hosted Jamf on a non-jamfcloud.com domain is refused by the host suffix. Mobile devices (/api/v2/mobile-devices) not included. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `jira` - Jira Cloud (incidents and change issues via JQL)
Secret env var holds '<account-email>:<api-token>' (HTTP basic). JQL is fixed to issuetype = Incident / Change (JSM defaults); projects with other issue-type names need a copy with different JQL. Jira timestamps look like 2026-11-02T09:15:30.123+0530 (offset without colon). reported_to_regulator_at is a site-specific custom field -> null. Changes: approvals/approvers/repo are null (JSM approvals are not returned by search); each row is the Jira change ticket itself (merged_at = resolution time). Uses the /search/jql endpoint (nextPageToken). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `jumpcloud` - JumpCloud
v1 list endpoints paginate with limit/skip (max limit 100): only the first 100 users/devices are read -> core_change_request 'offset pagination'. is_admin = JumpCloud 'sudo' flag (administrator on bound devices), not the JumpCloud console-admin role. STAGED users map to suspended. Devices carry no user mapping (person_id null). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `kandji` - Kandji (device list)
EU tenants use <subdomain>.api.eu.kandji.io: set settings.subdomain to '<name>' for US only; EU needs a copy with that host. Offset paged (limit<=300, offset): only the first 300 devices are read -> core_change_request 'offset pagination'. iPhone/iPad/Apple TV -> os null. FileVault/firewall status is only in /devices/{id}/details -> encrypted/firewall stay null (needs per-record sub-requests). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `keka` - Keka HR
Keka issues access tokens via an OAuth2 client-credentials grant (identity host kekaapi.com): supply a fresh token via the secret env var -> core_change_request 'OAuth token exchange'. employmentStatus 0=Working 1=Relieved. department/location are not mapped (not in the list payload). The page loop ends on an empty page (one extra request). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `knowbe4` - KnowBe4 (training enrollments)
settings.region is us | eu | ca | uk | de (API host <region>.api.knowbe4.com). Reporting-API token (Bearer). All enrollments are read, including Not Started / In Progress / Past Due ones whose completed_at is null: checks must count only rows with completed_at. score is not exposed (null). The page loop ends on an empty page (one extra request). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `linear` - Linear (users, incident-labelled issues)
Personal API keys go in the Authorization header WITHOUT a 'Bearer ' prefix (OAuth tokens use Bearer: set auth.prefix accordingly). Incidents = issues carrying a label named exactly 'incident' (label text is embedded in the query: edit the file for another label). Priority 1 urgent->critical, 2 high, 3 medium, 0/4 -> low. No MFA or last-login data in the users API. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `microsoft-entra-mfa` - Microsoft Entra ID MFA registration report (Graph)
Needs Graph permission AuditLog.Read.All (+ Reports.Read.All); Entra P1 licence. Token via client-credentials -> core_change_request 'OAuth token exchange'. Rows carry status=null / last_login=null; SQL checks merge them with microsoft-entra rows by (system, person_id). Two connectors are needed because a connector may only declare one 'accounts' dataset -> core_change_request 'multiple requests per dataset'. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `microsoft-entra` - Microsoft Entra ID users (Graph)
Needs Graph application permissions User.Read.All + AuditLog.Read.All (signInActivity needs Entra ID P1). The token is obtained out-of-band via client-credentials -> core_change_request 'OAuth token exchange'. MFA + admin flags come from the companion connector microsoft-entra-mfa (separate source, same system name, same person_id via UPN). email uses userPrincipalName (not mail) so it joins with the MFA report; it may differ from the HRIS work email. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `microsoft-intune` - Microsoft Intune managed devices (Graph)
Needs Graph application permission DeviceManagementManagedDevices.Read.All; token via client-credentials -> core_change_request 'OAuth token exchange'. iOS/Android devices map to os=null (contract only has windows/macos/linux). complianceState is not a contract field. screen_lock/antimalware/firewall/auto_update are not exposed by managedDevice list (would need device configuration reports). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `okta` - Okta
Okta list-users carries no MFA factor or admin-role data: mfa and is_admin stay null. Needs per-user sub-requests (/users/{id}/factors, /iam/assignees/users) -> core_change_request 'per-record sub-requests'. SSWS API token; OAuth service apps need a token exchange (not supported). Hosts under okta-emea.com / oktapreview.com / okta-gov.com are refused by the .okta.com suffix. DEPROVISIONED users are only returned with a filter. username is not mapped: Okta logins are email addresses and would defeat pseudonymisation. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `pagerduty` - PagerDuty (incidents)
Use a READ-ONLY REST API key (Authorization: Token token=<key>). Offset paged (limit<=100, offset/more): only the first 100 incidents are read -> core_change_request 'offset pagination'. resolved_at is approximated by last_status_change_at for resolved incidents. Severity: priority P1..P5 when priorities are enabled, else urgency (high->high, low->low). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `rippling` - Rippling
Offset paged (limit/offset): only the first 100 employees are read -> core_change_request 'offset pagination'. roleState mapping: ACTIVE/INIT -> active, TERMINATED (and anything unknown) -> terminated, INACTIVE -> leave (assumption: confirm live). manager is a Rippling id, not an email -> manager_id left null. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `slack` - Slack (users.list)
Needs a user token with users:read + users:read.email; has_2fa is only populated for workspace admins/owners' tokens and Enterprise Grid. Bots, apps and Slackbot are filtered out; deactivated users map to deprovisioned. Guests are included (no separate flag). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `snyk` - Snyk (issues)
links.next is a RELATIVE path, which next_url pagination cannot follow (the host guard needs an absolute https URL): only the first 100 issues are read -> core_change_request 'resolve relative next links against base_url'. EU/AU tenants (api.eu.snyk.io) pass the .snyk.io suffix. Snyk token goes in the Authorization header as 'token <value>'. 'ignored' issues map to closed only when status != open. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `springverify` - SpringVerify (India BGV)
Production host api-sa.in.springverify.com (sandbox api-acceptance-2-sa.in.springverify.com is NOT covered by the same base_url). The list envelope ({data:[...]}) is INFERRED from the webhook payload field names (candidate_id, email, overall_status_code, completed_date); the vendor guide documents the request (limit/offset) but not the list response -> verify on the first live run. Offset paged: only the first 100 candidates are read -> core_change_request 'offset pagination'. overall_status_code: 1 Completed -> clear; 5 Discrepancy / 6 Completed-with-exception -> consider; everything else (in progress, awaiting input, on hold, cancelled...) -> pending. Cancelled/closed are NOT distinguished. Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

### `zoho-people` - Zoho People (India DC)
Region fixed to the India data centre (people.zoho.in). Other DCs (.com .eu .com.au .jp) need a copy of this file with another host -> core_change_request 'multiple allowed host suffixes / templated host'. Access tokens expire hourly; refresh is out-of-band -> 'OAuth token exchange'. getRecords is offset-paged (sIndex, max 200): only the first 200 employees are read -> 'offset pagination'. Dates are returned in the org's configured date format: set Zoho People org date format to yyyy-MM-dd or start_date/end_date are not ISO. Manager mapping not available (Reporting_To is a display string). Field paths/response shape follow the vendor's public API documentation; not live-verified (see VERIFIED.md).

## Not shipped
* **Darwinbox** - its employee API is `POST` with credentials in the body; the read-only guard allows `POST` only for GraphQL queries. Use CSV import
  (`trust dataset import`) or see core change request 'read-only POST allow-list'.
* **Checkr / Certn** - no documented list endpoint with per-candidate result (Checkr) / response schema could not be confirmed (Certn).
* **1Password / LastPass** - skipped (not sure of a read-only user/MFA listing API). **AWS Inspector** - CLI based (`catalog/checks`).

## Core change requests (the connector model cannot express these)
1. **OAuth token exchange** (client-credentials, service-account JWT, Jamf `/auth/token`, Keka, Zoho refresh): supply a fresh token via the
   secret env var meanwhile.
2. **Offset pagination** (`limit`+`offset`/`skip`/`sIndex`/`$skip`): JumpCloud, Zoho People, Rippling, Kandji, PagerDuty, Azure DevOps,
   SpringVerify and Jamf read only the first page.
3. **Relative `next` links** (Snyk) and **continuation tokens in response headers** (Azure DevOps `x-ms-continuationtoken`).
4. **Template `settings.*` into the GraphQL text** (GitHub org): until then GitHub accounts/repos use the token user's organisation(s).
5. **Per-record sub-requests** (`foreach`): Okta factors/roles, GitHub branch protection and PR reviews, Kandji device details, GitLab/Bitbucket
   branch protection and approvals.
6. **Multiple requests per dataset** (merge): Entra needs two connectors (`microsoft-entra`, `microsoft-entra-mfa`).
7. **Several allowed host suffixes / templated host** (Okta EMEA/preview, Zoho regions, Darwinbox `.in`/`.com`, Kandji EU).
8. **Read-only POST allow-list** for report-style APIs (Darwinbox).
9. **JMESPath extras**: no `lower()`, string concatenation or date reformatting (BambooHR `0000-00-00`, Zoho date format, Jira offsets).
10. **DuckDB session**: `read_json` types ISO timestamps as `TIMESTAMPTZ`, which cannot be fetched to Python without `tzdata` (Windows) and whose
    casts depend on the machine's time zone. Core should `SET TimeZone='UTC'` after connect and depend on `tzdata`. The SQL pack works either way
    (see `docs/sqlchecks.md`).
