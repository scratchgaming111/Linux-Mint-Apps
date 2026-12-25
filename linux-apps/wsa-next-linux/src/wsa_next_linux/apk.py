"""Pure-Python APK inspector & Android Binary XML (AXML) parser.

Mirrors upstream src/apk/AppManifest.cpp + BinaryXml.cpp + Zip.cpp so Linux users
can inspect APKs, check ABIs/permissions, extract icons, and generate .desktop shortcuts
without requiring Android SDK build-tools (aapt2).
"""

from __future__ import annotations

import hashlib
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# Android binary XML chunk types
RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103

# Typed value data types
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12

UTF8_FLAG = 1 << 8


def _decode_length8(data: bytes, offset: int) -> tuple[int, int]:
    first = data[offset]
    offset += 1
    if first & 0x80:
        second = data[offset]
        offset += 1
        return ((first & 0x7F) << 8) | second, offset
    return first, offset


def _decode_length16(data: bytes, offset: int) -> tuple[int, int]:
    (first,) = struct.unpack_from("<H", data, offset)
    offset += 2
    if first & 0x8000:
        (second,) = struct.unpack_from("<H", data, offset)
        offset += 2
        return ((first & 0x7FFF) << 16) | second, offset
    return first, offset


def _parse_string_pool(data: bytes, chunk_start: int, chunk_size: int) -> list[str]:
    if chunk_size < 28:
        return []
    (
        _ctype,
        header_size,
        _csize,
        string_count,
        _style_count,
        flags,
        strings_start,
        _styles_start,
    ) = struct.unpack_from("<HHIIIIII", data, chunk_start)
    offsets_pos = chunk_start + header_size
    is_utf8 = bool(flags & UTF8_FLAG)
    pool_base = chunk_start + strings_start
    chunk_end = chunk_start + chunk_size

    out: list[str] = []
    for i in range(string_count):
        if offsets_pos + (i + 1) * 4 > chunk_end:
            break
        (str_offset,) = struct.unpack_from("<I", data, offsets_pos + i * 4)
        pos = pool_base + str_offset
        if pos >= chunk_end:
            out.append("")
            continue
        if is_utf8:
            _u16_len, pos = _decode_length8(data, pos)
            byte_len, pos = _decode_length8(data, pos)
            raw = data[pos : min(pos + byte_len, chunk_end)]
            out.append(raw.decode("utf-8", errors="replace"))
        else:
            u16_len, pos = _decode_length16(data, pos)
            raw = data[pos : min(pos + u16_len * 2, chunk_end)]
            out.append(raw.decode("utf-16le", errors="replace"))
    return out


@dataclass
class AxmlElement:
    name: str
    attributes: dict[str, str | int | bool] = field(default_factory=dict)


def parse_axml_elements(data: bytes) -> list[AxmlElement]:
    """Parse start elements and their attributes from AndroidManifest.xml (AXML)."""
    if len(data) < 8:
        return []
    root_type, header_size, total_size = struct.unpack_from("<HHI", data, 0)
    if root_type != RES_XML_TYPE:
        return []
    total_size = min(total_size, len(data))
    pos = header_size
    strings: list[str] = []
    elements: list[AxmlElement] = []

    while pos + 8 <= total_size:
        ctype, chdr_size, csize = struct.unpack_from("<HHI", data, pos)
        if csize < 8 or pos + csize > total_size:
            break
        if ctype == RES_STRING_POOL_TYPE:
            strings = _parse_string_pool(data, pos, csize)
        elif ctype == RES_XML_START_ELEMENT_TYPE and csize >= 36:
            _ns_idx, name_idx, attr_start, attr_size, attr_count = struct.unpack_from(
                "<IIHHH", data, pos + chdr_size
            )
            elem_name = strings[name_idx] if 0 <= name_idx < len(strings) else ""
            attrs: dict[str, str | int | bool] = {}
            attr_base = pos + chdr_size + attr_start
            for a in range(attr_count):
                ap = attr_base + a * attr_size
                if ap + 20 > pos + csize:
                    break
                _ans, aname_idx, raw_val_idx, _val_size, _val_res0, val_type, val_data = (
                    struct.unpack_from("<IIIHBBI", data, ap)
                )
                aname = strings[aname_idx] if 0 <= aname_idx < len(strings) else ""
                if not aname:
                    continue
                if raw_val_idx != 0xFFFFFFFF and 0 <= raw_val_idx < len(strings):
                    attrs[aname] = strings[raw_val_idx]
                elif val_type == TYPE_STRING and 0 <= val_data < len(strings):
                    attrs[aname] = strings[val_data]
                elif val_type == TYPE_INT_BOOLEAN:
                    attrs[aname] = val_data != 0
                elif val_type == TYPE_INT_DEC:
                    attrs[aname] = struct.unpack("<i", struct.pack("<I", val_data))[0]
                elif val_type == TYPE_INT_HEX:
                    attrs[aname] = f"0x{val_data:x}"
                else:
                    attrs[aname] = val_data
            elements.append(AxmlElement(name=elem_name, attributes=attrs))
        pos += csize
    return elements


@dataclass
class ApkInfo:
    path: Path
    file_size: int
    sha256: str
    package: str = ""
    version_name: str = ""
    version_code: int = 0
    min_sdk: int = 0
    target_sdk: int = 0
    label: str = ""
    abis: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    launchable_activity: str = ""
    icon_entry: str = ""
    dex_count: int = 0

    @property
    def display_name(self) -> str:
        if self.label and not self.label.startswith("@"):
            return self.label
        if self.package:
            return self.package.split(".")[-1].replace("_", " ").title()
        return self.path.stem


def _pick_best_icon(names: list[str]) -> str:
    icon_candidates = [
        n for n in names
        if re.match(r"^res/(mipmap|drawable).*(ic_launcher|app_icon|icon).*\.(png|webp)$", n, re.I)
        and "round" not in n.lower()
        and "foreground" not in n.lower()
        and "background" not in n.lower()
    ]
    if not icon_candidates:
        icon_candidates = [
            n for n in names
            if re.match(r"^res/(mipmap|drawable).*\.(png|webp)$", n, re.I)
            and "ic_launcher" in n.lower()
        ]
    if not icon_candidates:
        return ""

    density_rank = {
        "xxxhdpi": 6,
        "xxhdpi": 5,
        "xhdpi": 4,
        "hdpi": 3,
        "mdpi": 2,
        "ldpi": 1,
    }

    def score(entry: str) -> tuple[int, int, str]:
        low = entry.lower()
        rank = 0
        for key, val in density_rank.items():
            if key in low:
                rank = val
                break
        is_png = 1 if low.endswith(".png") else 0
        return (rank, is_png, entry)

    return max(icon_candidates, key=score)


def inspect_apk(apk_path: Path | str) -> ApkInfo:
    path = Path(apk_path)
    if not path.is_file():
        raise FileNotFoundError(f"APK file not found: {path}")

    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)

    info = ApkInfo(
        path=path,
        file_size=path.stat().st_size,
        sha256=digest.hexdigest(),
    )

    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        abis = set()
        for name in names:
            if name.startswith("lib/") and "/" in name[4:]:
                abis.add(name.split("/")[1])
            elif re.match(r"^classes\d*\.dex$", name):
                info.dex_count += 1
        info.abis = sorted(abis)
        info.icon_entry = _pick_best_icon(names)

        if "AndroidManifest.xml" in names:
            manifest_bytes = zf.read("AndroidManifest.xml")
            elements = parse_axml_elements(manifest_bytes)
            current_activity = ""
            has_main = False
            has_launcher = False
            for elem in elements:
                if elem.name == "manifest":
                    info.package = str(elem.attributes.get("package", ""))
                    info.version_name = str(elem.attributes.get("versionName", ""))
                    vc = elem.attributes.get("versionCode", 0)
                    info.version_code = vc if isinstance(vc, int) else 0
                elif elem.name == "uses-sdk":
                    ms = elem.attributes.get("minSdkVersion", 0)
                    ts = elem.attributes.get("targetSdkVersion", 0)
                    info.min_sdk = ms if isinstance(ms, int) else 0
                    info.target_sdk = ts if isinstance(ts, int) else 0
                elif elem.name == "application":
                    lbl = elem.attributes.get("label", "")
                    if isinstance(lbl, str):
                        info.label = lbl
                elif elem.name == "uses-permission":
                    perm = str(elem.attributes.get("name", ""))
                    if perm and perm not in info.permissions:
                        info.permissions.append(perm)
                elif elem.name == "activity":
                    current_activity = str(elem.attributes.get("name", ""))
                    has_main = False
                    has_launcher = False
                elif elem.name == "action":
                    if elem.attributes.get("name") == "android.intent.action.MAIN":
                        has_main = True
                elif elem.name == "category":
                    if elem.attributes.get("name") == "android.intent.category.LAUNCHER":
                        has_launcher = True
                if has_main and has_launcher and current_activity and not info.launchable_activity:
                    info.launchable_activity = current_activity
    return info


def extract_apk_icon(apk_path: Path | str, out_path: Path | str) -> Path | None:
    """Extract the highest-resolution launcher icon from an APK into out_path."""
    info = inspect_apk(apk_path)
    if not info.icon_entry:
        return None
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(info.path, "r") as zf:
        raw = zf.read(info.icon_entry)
    if info.icon_entry.lower().endswith(".webp") and target.suffix.lower() == ".png":
        try:
            import io
            from PIL import Image

            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            img.save(target, format="PNG")
            return target
        except Exception:
            target = target.with_suffix(".webp")
    target.write_bytes(raw)
    return target
