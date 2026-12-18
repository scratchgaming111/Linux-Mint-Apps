# GitHub Uploader

Native Linux Mint / Debian desktop and CLI application for uploading local projects and folders to GitHub.

## Features

- **Flexible Source Folders**: Defaults to `/home/linux/Projects`, lets you include extra folders (or drag & drop them), select/deselect individual project subfolders, and remove or restore the default `/home/linux/Projects` location anytime.
- **3 Target Repository Workflows**:
  1. **Paste / Share GitHub Link** or pick from saved/provided repositories (pre-loaded with `https://github.com/scratchgaming111/Linux-Mint-Apps.git`).
  2. **Browse Existing GitHub Repositories** from your authenticated account.
  3. **Create New Repository with Smart Recommendations**: inspects your folders to recommend repo name, description, visibility, `.gitignore`, `README.md`, and topics.
- **Authentication Options**:
  - Personal Access Token (API Key) stored in system keyring (`libsecret`) when available or `0600` local config.
  - OAuth Device Flow browser login.
  - System Git / SSH credentials mode.
- **Standard Git Setup & Security**: Runs `README.md` initialization, `git init`, `git add`, `git commit`, `git branch -M main`, `git remote add origin`, and `git push -u origin main` using ephemeral `GIT_ASKPASS` so tokens are never written into `.git/config`.
- **Automatic `.env` Exclusion & Setup Guide**: Automatically excludes and ignores `.env` / `.env.*` / `*.env` files during upload (while preserving `.env.example` and keeping local `.env` files intact on disk) and generates `ENV_SETUP.md` explaining what to do and which variables to configure (without ever exposing secret values).

## Build `.deb` Package

```bash
./build-deb.sh
```

The built package is written to `dist/github-uploader_1.0.0_all.deb`.
