# GitHub Uploader

Native Linux Mint / Debian desktop and CLI application for uploading local projects and folders to GitHub.

## Features

- **Flexible Source Folders**: Defaults to `/home/linux/Projects`, lets you include extra folders (or drag & drop them), select/deselect individual project subfolders, and remove or restore the default `/home/linux/Projects` location anytime.
- **3 Target Repository Workflows**:
  1. **Paste / Share GitHub Link** or pick from saved/provided repositories (pre-loaded with `https://github.com/scratchgaming111/Linux-Mint-Apps.git`).
  2. **Browse Existing GitHub Repositories** from your authenticated account.
  3. **Create New Repository with Smart Recommendations**: inspects your folders to recommend repo name, description, visibility, `.gitignore`, `README.md`, and topics.
- **Authentication Options**:
  - `GITHUB_TOKEN` from environment or **Env Manager** vault (checked first automatically — works for GUI, CLI, and hourly auto-sync!).
  - Personal Access Token (API Key) stored in system keyring (`libsecret`) when available or `0600` local config.
  - OAuth Device Flow browser login.
  - System Git / SSH credentials mode.
- **Automatic New-Version Release Uploads**: Scans `dist/*.deb` packages across your projects and automatically creates versioned **GitHub Releases** (e.g. `deb-manager-v1.5.0`) with the `.deb` attached as a release asset whenever a new version is built — keeping git history small while making every `.deb` downloadable from GitHub!
- **CLI Tools**: Headless commands for diagnostics (`--status`), repository listing (`--list-repos`), release syncing (`--sync-releases`), recommendations (`--recommend`), dry-run preview (`--dry-run`), repository creation (`--create-repo`), and upload (`--cli --pull-rebase --include-deb`).
- **Standard Git Setup & Security**: Runs `README.md` initialization, `git init`, `git add`, `git commit`, `git branch -M main`, `git remote add origin`, and `git push -u origin main` using ephemeral `GIT_ASKPASS` so tokens are never written into `.git/config`. Config saves atomically with `0600` permissions, and `ghp_` / `github_pat_` / `gho_` / `ghu_` / `ghs_` / `ghr_` tokens are redacted from logs.
- **Automatic `.env` Exclusion & Setup Guide**: Automatically excludes and ignores `.env` / `.env.*` / `*.env` files during upload (while preserving `.env.example` and keeping local `.env` files intact on disk) and generates `ENV_SETUP.md` explaining what to do and which variables to configure (without ever exposing secret values).

## CLI Usage

```bash
github-uploader --status                                # Show auth, folders, saved repos & system git tools
github-uploader --list-repos                            # List accessible GitHub repos (paginated)
github-uploader --sync-releases                         # Create GitHub Releases & upload new dist/*.deb versions
github-uploader --sync-releases --dry-run               # Preview new releases without uploading
github-uploader --recommend                             # Print smart repo setup recommendations
github-uploader --cli --mirror-local --message "sync"  # Match local deletions while keeping history
github-uploader --cli --create-repo --message "init"    # Create recommended repo and push
```

## Build `.deb` Package

```bash
./build-deb.sh
```

The built package is written to `dist/github-uploader_1.4.1_all.deb`.

## Install

```bash
sudo apt install ./dist/github-uploader_1.4.1_all.deb
```
