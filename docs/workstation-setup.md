# Rebuilding the TrustKit workstation

Everything needed to rebuild this machine is in one of three places. Client data is only ever in the third.

| What | Where | Contains client data? |
|---|---|---|
| Platform code, docs, tests | GitHub, `Krishay-Keshwani/trustkit` (**public**; no licence, so all rights reserved) | No, and it must stay that way: anything pushed is world-readable |
| Hermes `grc` profile setup (SOUL.md, profile and config, its 13 compliance skills, monitor script, cron job) and the default profile's self-authored skills | this repo, `hermes/` (written by `trust workstation snapshot`) | No: every file is scanned, and the snapshot refuses on any real email address, secret or private key |
| Which skills to reinstall, pinned to source commits | this repo, `hermes/skills-manifest.json` | No |
| Client repos (evidence, datasets incl. identity map and salt, portal `app.db`), the full Hermes `grc` profile export (sessions, memories), skills manifest | encrypted backup `trustkit-workstation-<UTC stamp>.tar.age` on local storage | **Yes, encrypted** |

Client data never goes to GitHub (client repos have no remote and a pre-push guard; `trust doctor` checks) and never
to a cloud-synced folder: `trust workstation backup` refuses any destination inside a git work tree, Google Drive,
OneDrive, Dropbox or iCloud.

## Keeping it current

```powershell
trust workstation snapshot          # after changing the grc profile, its skills, or installing skills; then commit hermes/
trust workstation check-dest E:\TrustKit-Backups
trust workstation backup --dest E:\TrustKit-Backups     # recipient from $env:TRUST_BACKUP_AGE_RECIPIENT
```

Backups are encrypted with [age](https://age-encryption.org) 1.4 to a **public** key, so they run unattended. age 1.4
makes post-quantum hybrid keys by default (`age1pq1…`, about 2,000 characters); both these and classic `age1…` keys are
accepted. winget does not always put `age` on PATH; `trust workstation backup` also looks in winget's package folder
(or set `TRUST_AGE_BIN`). The private
key (`AGE-SECRET-KEY-…`) is never stored on this machine: keep it offline (password manager plus a printed copy in a
safe place). Without it, no backup can be read. Test a restore at least quarterly.

One-time key setup (prints only the public key):

```powershell
winget install FiloSottile.age
age-keygen -o E:\age-key.txt          # write straight to the offline medium, not to C:
# copy the "Public key: age1..." line into a user environment variable:
setx TRUST_BACKUP_AGE_RECIPIENT age1...
```

## Rebuild from scratch

1. Install Git, uv, Python 3.12+, Hermes (`hermes setup`), and age (`winget install --id FiloSottile.age --exact`).
2. Platform: `git clone https://github.com/Krishay-Keshwani/trustkit C:\Users\<you>\compliance\platform`, then
   `uv sync` and `uv run playwright install chromium`. For pushing, sign in with a project-only GitHub login
   (see "GitHub sign-in for this repo" below).
3. Restore the latest backup to a local folder:
   `age -d -i E:\age-key.txt trustkit-workstation-<stamp>.tar.age | tar -x -C C:\restore`
   Then check every file against the manifest: each `MANIFEST.json` `sha256` entry must match.
   Every folder under `clients\` is included, even one without `program.yaml` (older or half-set-up clients).
4. Client repos: move `C:\restore\trustkit-workstation-<stamp>\clients\*` to `C:\Users\<you>\compliance\clients\`, then
   for each client run `trust evidence verify <slug>` (evidence chain) and `trust doctor` (no remotes, push guard).
5. Hermes profile: `hermes profile import C:\restore\…\hermes\grc-profile.tar.gz`. If the export is unavailable,
   rebuild it from the repo: `hermes profile create grc`, then copy `hermes/grc/SOUL.md`, `profile.yaml`, `config.yaml`,
   `skills/compliance/` and `scripts/` into the profile folder and recreate the cron job from `hermes/grc/cron-jobs.json`.
   API keys are not in any backup; enter them again with `hermes setup`.
6. Skills: for every `hub` entry in `hermes/skills-manifest.json`, run
   `hermes skills install <identifier> --category <first part of install_path> --yes`. The `manual_copies` entries
   were installed by hand after an admin-approved review, so reinstall them only from the pinned source listed there, and
   re-review any newer version first. Copy `hermes/default/skills/*` into the default profile's skills folder.
7. Run `trust doctor`, the full test suite (`uv run pytest -q -p no:cacheprovider -n 6`), and `trust parity`.

## GitHub sign-in for this repo

The repo pushes as `Krishay-Keshwani` without changing the machine's global GitHub login:

```bash
GH_CONFIG_DIR=C:/Users/<you>/.config/gh-trustkit gh auth login --hostname github.com --git-protocol https --web --insecure-storage
git config --local credential.helper ""
git config --local --add credential.helper '!GH_CONFIG_DIR=C:/Users/<you>/.config/gh-trustkit gh auth git-credential'
```

The token file lives in that folder (readable only by your Windows user), never in the repo.
