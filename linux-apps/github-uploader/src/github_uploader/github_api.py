"""GitHub REST API client, link parser, and OAuth device flow helpers."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any
from urllib.parse import quote

import requests

from . import __version__

GITHUB_API_BASE = "https://api.github.com"
GITHUB_TOKEN_NEW_URL = (
    "https://github.com/settings/tokens/new"
    "?scopes=repo,read:user&description=GitHub%20Uploader"
)
GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
GITHUB_DEVICE_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_DEVICE_VERIFY_URL = "https://github.com/login/device"

_HTTPS_RE = re.compile(
    r"^https?://(?:[^@/]+@)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_SSH_RE = re.compile(
    r"^git@github\.com:(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_SLUG_RE = re.compile(r"^(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?$")


class GitHubApiError(RuntimeError):
    """Raised when a GitHub API request fails or returns an unexpected payload."""

    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ParsedGitHubRepo:
    """Normalized representation of a GitHub repository link."""

    owner: str
    repo: str
    https_url: str
    ssh_url: str
    web_url: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass
class GitHubUserInfo:
    """Authenticated GitHub user profile summary."""

    login: str
    name: str
    email: str
    scopes: list[str]
    html_url: str
    user_id: int = 0
    noreply_email: str = ""


@dataclass
class RepoInfo:
    """Remote GitHub repository metadata."""

    owner: str
    name: str
    full_name: str
    clone_url: str
    ssh_url: str
    html_url: str
    private: bool
    default_branch: str
    description: str
    is_empty: bool


@dataclass
class DeviceFlowChallenge:
    """OAuth Device Flow challenge returned by GitHub."""

    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


@dataclass
class ReleaseInfo:
    """Metadata for a GitHub Release and its uploaded asset filenames."""

    id: int
    tag_name: str
    name: str
    html_url: str
    upload_url: str
    asset_names: list[str]



def parse_github_link(raw_link: str) -> ParsedGitHubRepo:
    """Parse HTTPS, SSH, or owner/repo GitHub references into normalized URLs."""
    cleaned = raw_link.strip()
    if not cleaned:
        raise ValueError("GitHub repository link cannot be empty.")

    for pattern in (_HTTPS_RE, _SSH_RE, _SLUG_RE):
        match = pattern.match(cleaned)
        if match:
            owner = match.group("owner")
            repo = match.group("repo")
            if repo.endswith(".git"):
                repo = repo[:-4]
            return ParsedGitHubRepo(
                owner=owner,
                repo=repo,
                https_url=f"https://github.com/{owner}/{repo}.git",
                ssh_url=f"git@github.com:{owner}/{repo}.git",
                web_url=f"https://github.com/{owner}/{repo}",
            )

    raise ValueError(
        "Invalid GitHub repository link. Expected https://github.com/owner/repo.git, "
        "git@github.com:owner/repo.git, or owner/repo."
    )


def sanitize_repo_name(name: str) -> str:
    """Convert an arbitrary folder name into a valid GitHub repository slug."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip(".-")
    return cleaned or "my-project"


class GitHubClient:
    """Minimal, synchronous GitHub REST API v3 client."""

    def __init__(
        self,
        token: str = "",
        session: requests.Session | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.token = token.strip()
        self.session = session or requests.Session()
        self.timeout = timeout

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"github-uploader/{__version__}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> requests.Response:
        url = path if path.startswith("http") else f"{GITHUB_API_BASE}{path}"
        try:
            resp = self.session.request(
                method=method,
                url=url,
                headers=self._headers(),
                params=params,
                json=json_body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise GitHubApiError(f"Network error contacting GitHub: {exc}") from exc

        if resp.status_code >= 400:
            detail = ""
            try:
                payload = resp.json()
                detail = payload.get("message", "")
                errors = payload.get("errors")
                if isinstance(errors, list) and errors:
                    first = errors[0]
                    if isinstance(first, dict) and first.get("message"):
                        detail = f"{detail}: {first['message']}"
            except Exception:
                detail = resp.text.strip()[:200]
            raise GitHubApiError(
                f"GitHub API error ({resp.status_code}): {detail or resp.reason}",
                status_code=resp.status_code,
            )
        return resp

    def verify_token(self) -> GitHubUserInfo:
        """Validate the configured token and return the authenticated user's profile."""
        if not self.token:
            raise GitHubApiError("No API token configured.", status_code=401)
        resp = self._request("GET", "/user")
        data = resp.json()
        raw_scopes = resp.headers.get("X-OAuth-Scopes", "")
        scopes = [s.strip() for s in raw_scopes.split(",") if s.strip()]
        login = str(data.get("login", ""))
        user_id = int(data.get("id") or 0)
        noreply = (
            f"{user_id}+{login}@users.noreply.github.com"
            if user_id and login
            else (f"{login}@users.noreply.github.com" if login else "")
        )
        # Only use profile email if public; otherwise prefer noreply to avoid GH007 rejections.
        public_email = str(data.get("email") or "").strip()
        email = public_email or noreply or self._fetch_primary_email()
        return GitHubUserInfo(
            login=login,
            name=str(data.get("name") or login or ""),
            email=email,
            scopes=scopes,
            html_url=str(data.get("html_url", "")),
            user_id=user_id,
            noreply_email=noreply,
        )

    def _fetch_primary_email(self) -> str:
        try:
            resp = self._request("GET", "/user/emails")
            emails = resp.json()
            if isinstance(emails, list):
                for item in emails:
                    if item.get("primary") and item.get("verified"):
                        return str(item.get("email", ""))
                for item in emails:
                    if item.get("email"):
                        return str(item["email"])
        except GitHubApiError:
            pass
        return ""

    def list_repositories(self, limit: int = 100) -> list[RepoInfo]:
        """List repositories accessible to the authenticated user (paginated)."""
        if not self.token:
            raise GitHubApiError("API key / login required to list your repositories.", status_code=401)
        remaining = max(int(limit), 1)
        results: list[RepoInfo] = []
        page = 1
        while remaining > 0:
            per_page = min(remaining, 100)
            resp = self._request(
                "GET",
                "/user/repos",
                params={
                    "per_page": per_page,
                    "page": page,
                    "sort": "updated",
                    "affiliation": "owner,collaborator,organization_member",
                },
            )
            items = resp.json()
            if not isinstance(items, list) or not items:
                break
            results.extend(self._repo_from_json(item) for item in items)
            if len(items) < per_page:
                break
            remaining -= len(items)
            page += 1
        return results

    def inspect_repository(self, owner: str, repo: str) -> RepoInfo | None:
        """Inspect a repository by owner/name. Returns None if 404 Not Found."""
        try:
            resp = self._request("GET", f"/repos/{quote(owner)}/{quote(repo)}")
        except GitHubApiError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = resp.json()
        info = self._repo_from_json(data)
        # Check if empty by querying branches when size == 0
        if data.get("size", 0) == 0:
            try:
                branches = self._request(
                    "GET", f"/repos/{quote(owner)}/{quote(repo)}/branches", params={"per_page": 1}
                ).json()
                info.is_empty = isinstance(branches, list) and len(branches) == 0
            except GitHubApiError:
                info.is_empty = True
        return info

    def create_repository(
        self,
        name: str,
        *,
        description: str = "",
        private: bool = False,
        auto_init: bool = False,
        topics: list[str] | None = None,
    ) -> RepoInfo:
        """Create a new GitHub repository for the authenticated user."""
        if not self.token:
            raise GitHubApiError("API key / login required to create a repository.", status_code=401)
        payload: dict[str, Any] = {
            "name": sanitize_repo_name(name),
            "description": description.strip()[:350],
            "private": private,
            "auto_init": auto_init,
        }
        resp = self._request("POST", "/user/repos", json_body=payload)
        info = self._repo_from_json(resp.json())
        info.is_empty = not auto_init

        if topics:
            clean_topics = [
                re.sub(r"[^a-z0-9-]", "-", t.lower()).strip("-")[:50]
                for t in topics
                if t.strip()
            ]
            clean_topics = [t for t in clean_topics if t][:20]
            if clean_topics:
                try:
                    self._request(
                        "PUT",
                        f"/repos/{quote(info.owner)}/{quote(info.name)}/topics",
                        json_body={"names": clean_topics},
                    )
                except GitHubApiError:
                    pass
        return info

    def request_device_code(self, client_id: str, scope: str = "repo read:user") -> DeviceFlowChallenge:
        """Initiate GitHub OAuth Device Flow for browser-based desktop login."""
        cid = client_id.strip()
        if not cid:
            raise GitHubApiError("OAuth Client ID is required for Device Flow login.")
        try:
            resp = self.session.post(
                GITHUB_DEVICE_CODE_URL,
                headers={"Accept": "application/json", "User-Agent": f"github-uploader/{__version__}"},
                data={"client_id": cid, "scope": scope},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise GitHubApiError(f"Failed to start GitHub Device Flow: {exc}") from exc

        if "error" in data:
            raise GitHubApiError(data.get("error_description") or data["error"])
        return DeviceFlowChallenge(
            device_code=str(data["device_code"]),
            user_code=str(data["user_code"]),
            verification_uri=str(data.get("verification_uri", GITHUB_DEVICE_VERIFY_URL)),
            expires_in=int(data.get("expires_in", 900)),
            interval=int(data.get("interval", 5)),
        )

    def poll_device_token(self, client_id: str, device_code: str) -> tuple[str, str, int]:
        """Poll GitHub OAuth token endpoint once. Returns (status, token, new_interval)."""
        try:
            resp = self.session.post(
                GITHUB_DEVICE_TOKEN_URL,
                headers={"Accept": "application/json", "User-Agent": f"github-uploader/{__version__}"},
                data={
                    "client_id": client_id.strip(),
                    "device_code": device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise GitHubApiError(f"OAuth polling failed: {exc}") from exc

        if "access_token" in data:
            return "authorized", str(data["access_token"]), 0

        err = str(data.get("error", ""))
        if err == "authorization_pending":
            return "pending", "", 0
        if err == "slow_down":
            return "slow_down", "", int(data.get("interval", 10))
        if err in ("expired_token", "access_denied"):
            raise GitHubApiError(data.get("error_description") or err)
        raise GitHubApiError(data.get("error_description") or err or "Unknown OAuth response")

    def list_releases(self, owner: str, repo: str, limit: int = 100) -> list[ReleaseInfo]:
        """List releases on a repository (paginated)."""
        remaining = max(int(limit), 1)
        results: list[ReleaseInfo] = []
        page = 1
        while remaining > 0:
            per_page = min(remaining, 100)
            resp = self._request(
                "GET",
                f"/repos/{quote(owner)}/{quote(repo)}/releases",
                params={"per_page": per_page, "page": page},
            )
            items = resp.json()
            if not isinstance(items, list) or not items:
                break
            results.extend(self._release_from_json(item) for item in items if isinstance(item, dict))
            if len(items) < per_page:
                break
            remaining -= len(items)
            page += 1
        return results

    def create_release(
        self,
        owner: str,
        repo: str,
        *,
        tag_name: str,
        name: str,
        body: str = "",
        target_commitish: str = "main",
        prerelease: bool = False,
    ) -> ReleaseInfo:
        """Create a new GitHub Release."""
        if not self.token:
            raise GitHubApiError("API key / GITHUB_TOKEN required to create releases.", status_code=401)
        payload = {
            "tag_name": tag_name,
            "name": name,
            "body": body,
            "target_commitish": target_commitish,
            "draft": False,
            "prerelease": prerelease,
        }
        resp = self._request("POST", f"/repos/{quote(owner)}/{quote(repo)}/releases", json_body=payload)
        return self._release_from_json(resp.json())

    def upload_release_asset(
        self,
        release: ReleaseInfo,
        file_path: Any,
        *,
        content_type: str = "application/vnd.debian.binary-package",
        timeout: float = 300.0,
    ) -> str:
        """Upload a local binary file as an asset on an existing GitHub Release."""
        from pathlib import Path

        if not self.token:
            raise GitHubApiError("API key / GITHUB_TOKEN required to upload release assets.", status_code=401)
        path = Path(file_path)
        if not path.is_file():
            raise GitHubApiError(f"Release asset file not found: {path}")

        base_upload = release.upload_url.split("{", 1)[0]
        url = f"{base_upload}?name={quote(path.name)}"
        headers = self._headers({"Content-Type": content_type})
        try:
            with path.open("rb") as handle:
                resp = self.session.post(url, headers=headers, data=handle, timeout=timeout)
        except requests.RequestException as exc:
            raise GitHubApiError(f"Failed to upload asset {path.name}: {exc}") from exc

        if resp.status_code >= 400:
            detail = ""
            try:
                payload = resp.json()
                detail = str(payload.get("message") or "")
            except Exception:
                detail = (resp.text or "")[:200]
            raise GitHubApiError(
                f"GitHub asset upload error ({resp.status_code}) for {path.name}: {detail or resp.reason}",
                status_code=resp.status_code,
            )
        return path.name

    @staticmethod
    def _release_from_json(data: dict[str, Any]) -> ReleaseInfo:
        assets = data.get("assets") or []
        asset_names = [str(a.get("name", "")) for a in assets if isinstance(a, dict) and a.get("name")]
        return ReleaseInfo(
            id=int(data.get("id") or 0),
            tag_name=str(data.get("tag_name", "")),
            name=str(data.get("name") or data.get("tag_name", "")),
            html_url=str(data.get("html_url", "")),
            upload_url=str(data.get("upload_url", "")),
            asset_names=asset_names,
        )

    @staticmethod
    def _repo_from_json(data: dict[str, Any]) -> RepoInfo:
        owner_obj = data.get("owner") or {}
        return RepoInfo(
            owner=str(owner_obj.get("login", "")),
            name=str(data.get("name", "")),
            full_name=str(data.get("full_name", "")),
            clone_url=str(data.get("clone_url", "")),
            ssh_url=str(data.get("ssh_url", "")),
            html_url=str(data.get("html_url", "")),
            private=bool(data.get("private", False)),
            default_branch=str(data.get("default_branch") or "main"),
            description=str(data.get("description") or ""),
            is_empty=bool(data.get("size", 0) == 0),
        )
