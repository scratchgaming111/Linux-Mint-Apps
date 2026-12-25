"""Upstream wesmar/wsa-next release manifest parser, validator, and loader."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import APP_TITLE, __version__
from .config import detect_host_arch

VALID_KINDS = {"disk", "file", "archive"}
RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def is_hex64(value: str) -> bool:
    if len(value) != 64:
        return False
    return all(c in "0123456789abcdefABCDEF" for c in value)


def safe_target(path: str, *, allow_dot: bool = False) -> bool:
    """Validate that a manifest target cannot escape the install directory."""
    if not path:
        return False
    if allow_dot and path == ".":
        return True
    if ":" in path or path.startswith(("/", "\\")):
        return False
    parts = path.replace("\\", "/").split("/")
    for part in parts:
        if not part or part in (".", ".."):
            return False
        stem = part.split(".")[0].lower()
        if stem in RESERVED_NAMES:
            return False
        if any(ch in part for ch in '*?"<>|'):
            return False
    return True


def resolve_url(base: str, relative: str) -> str:
    if "://" in relative:
        return relative
    return urllib.parse.urljoin(base, relative)


@dataclass
class Component:
    id: str
    kind: str  # disk | file | archive
    target: str
    url: str
    packed_size: int
    packed_sha256: str
    size: int = 0
    sha256: str = ""
    version: str = ""
    optional: bool = False

    def is_windows_only(self) -> bool:
        """Identify Windows-host-only components that Linux does not need to extract."""
        return self.id in ("windows", "wsapatch")


@dataclass
class AppRelease:
    version: str
    url: str
    size: int
    sha256: str
    minimum: str = ""


@dataclass
class KernelSuRelease:
    tag: str
    version: int


@dataclass
class Manifest:
    source: str
    name: str
    version: str
    android: str
    variant: str
    arch: str
    min_windows_build: int = 0
    components: list[Component] = field(default_factory=list)
    nogapps_components: list[Component] = field(default_factory=list)
    app: AppRelease | None = None
    kernelsu: KernelSuRelease | None = None
    grows_data: bool = False
    raw: str = ""
    catalog_present: bool = False

    def find(self, component_id: str) -> Component | None:
        for c in self.components:
            if c.id == component_id:
                return c
        return None

    def has_nogapps(self) -> bool:
        return bool(self.nogapps_components)

    def components_for(
        self,
        *,
        no_gapps: bool = False,
        linux_only: bool = False,
    ) -> list[Component]:
        out = list(self.components)
        if no_gapps and self.nogapps_components:
            replacements = {c.id: c for c in self.nogapps_components}
            out = [replacements.get(c.id, c) for c in out]
        if linux_only:
            out = [c for c in out if not c.is_windows_only()]
        return out

    def total_packed_bytes(self, *, no_gapps: bool = False, linux_only: bool = True) -> int:
        return sum(
            c.packed_size for c in self.components_for(no_gapps=no_gapps, linux_only=linux_only)
        )

    def total_unpacked_bytes(self, *, no_gapps: bool = False, linux_only: bool = True) -> int:
        return sum(
            c.size for c in self.components_for(no_gapps=no_gapps, linux_only=linux_only)
        )


def _parse_component(item: dict[str, Any], base_url: str, default_version: str) -> Component:
    for key in ("id", "kind", "target", "url", "packedSha256", "packedSize"):
        if key not in item:
            raise ValueError(f"manifest component missing required field: {key!r}")

    cid = str(item["id"])
    kind = str(item["kind"])
    if kind not in VALID_KINDS:
        raise ValueError(f"unknown component kind {kind!r} for {cid!r}")

    target = str(item["target"])
    if not safe_target(target, allow_dot=(kind == "archive")):
        raise ValueError(f"unsafe target path {target!r} for {cid!r}")

    packed_sha = str(item["packedSha256"]).lower()
    if not is_hex64(packed_sha):
        raise ValueError(f"invalid packedSha256 for {cid!r}")

    sha = str(item.get("sha256", "")).lower()
    if sha and not is_hex64(sha):
        raise ValueError(f"invalid sha256 for {cid!r}")

    packed_size = int(item["packedSize"])
    if packed_size < 0:
        raise ValueError(f"invalid packedSize for {cid!r}")

    return Component(
        id=cid,
        kind=kind,
        target=target,
        url=resolve_url(base_url, str(item["url"])),
        packed_size=packed_size,
        packed_sha256=packed_sha,
        size=int(item.get("size", 0) or 0),
        sha256=sha,
        version=str(item.get("version") or default_version),
        optional=bool(item.get("optional", False)),
    )


def parse_manifest(
    text: str,
    source_url: str,
    *,
    allow_other_arch: bool = False,
) -> Manifest:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("manifest root must be a JSON object")
    if int(data.get("format", 0)) != 1:
        raise ValueError(f"unsupported manifest format: {data.get('format')!r}")

    version = str(data.get("version", "")).strip()
    if not version:
        raise ValueError("manifest missing version")

    arch = str(data.get("arch", "x64")).lower()
    host_arch = detect_host_arch()
    if not allow_other_arch and arch != host_arch:
        raise ValueError(
            f"manifest arch {arch!r} does not match host arch {host_arch!r} "
            "(pass allow_other_arch=True to inspect anyway)"
        )

    components: list[Component] = []
    seen: set[str] = set()
    for raw_item in data.get("components", []):
        comp = _parse_component(raw_item, source_url, version)
        if comp.id in seen:
            raise ValueError(f"duplicate component id: {comp.id!r}")
        seen.add(comp.id)
        components.append(comp)
    if not components:
        raise ValueError("manifest contains no components")

    base_map = {c.id: c for c in components}
    nogapps_components: list[Component] = []
    ng_block = data.get("noGapps")
    if isinstance(ng_block, dict):
        parsed_ng: list[Component] = []
        ng_seen: set[str] = set()
        valid = True
        for raw_item in ng_block.get("components", []):
            try:
                alt = _parse_component(raw_item, source_url, version)
            except ValueError:
                valid = False
                break
            base = base_map.get(alt.id)
            if (
                base is None
                or base.kind != alt.kind
                or base.target != alt.target
                or base.optional != alt.optional
                or alt.id in ng_seen
            ):
                valid = False
                break
            ng_seen.add(alt.id)
            parsed_ng.append(alt)
        if valid and parsed_ng:
            nogapps_components = parsed_ng

    app_release: AppRelease | None = None
    app_block = data.get("app")
    if isinstance(app_block, dict):
        a_ver = str(app_block.get("version", ""))
        a_url = str(app_block.get("url", ""))
        a_size = int(app_block.get("size", 0) or 0)
        a_sha = str(app_block.get("sha256", "")).lower()
        if a_ver and a_url and a_size > 0 and is_hex64(a_sha):
            app_release = AppRelease(
                version=a_ver,
                url=resolve_url(source_url, a_url),
                size=a_size,
                sha256=a_sha,
                minimum=str(app_block.get("minimum", "")),
            )

    ksu_release: KernelSuRelease | None = None
    ksu_block = data.get("kernelsu")
    if isinstance(ksu_block, dict):
        tag = str(ksu_block.get("tag", ""))
        ksu_ver = int(ksu_block.get("version", 0) or 0)
        if (
            1 < len(tag) < 32
            and tag.startswith("v")
            and all(ch.isdigit() or ch == "." for ch in tag[1:])
            and ksu_ver > 0
        ):
            ksu_release = KernelSuRelease(tag=tag, version=ksu_ver)

    return Manifest(
        source=source_url,
        name=str(data.get("name", "WSA-Next")),
        version=version,
        android=str(data.get("android", "")),
        variant=str(data.get("variant", "")),
        arch=arch,
        min_windows_build=int(data.get("minWindowsBuild", 0) or 0),
        components=components,
        nogapps_components=nogapps_components,
        app=app_release,
        kernelsu=ksu_release,
        grows_data=bool(data.get("growsData", False)),
        raw=text,
    )


def fetch_manifest(
    url: str,
    *,
    timeout: float = 20.0,
    allow_other_arch: bool = False,
) -> Manifest:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme in ("file", "") and Path(parsed.path).is_file():
        raw = Path(parsed.path).read_text(encoding="utf-8")
        return parse_manifest(raw, url, allow_other_arch=allow_other_arch)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"{APP_TITLE}/{__version__} (Linux)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(1 << 20).decode("utf-8")
    manifest = parse_manifest(raw, url, allow_other_arch=allow_other_arch)

    # Check if manifest.cat is published alongside (Windows Authenticode catalog)
    cat_url = resolve_url(url, "manifest.cat")
    try:
        cat_req = urllib.request.Request(cat_url, method="HEAD")
        with urllib.request.urlopen(cat_req, timeout=5.0) as cat_resp:
            manifest.catalog_present = cat_resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        manifest.catalog_present = False
    return manifest


def human_bytes(num: int) -> str:
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(value) < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num} B"
