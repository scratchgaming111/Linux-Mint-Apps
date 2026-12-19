#!/usr/bin/env python3
"""
Patches AoC2.jar to boot ModBridgeLoader (Nashorn HTTP bridge) on game startup.
Always preserves an untouched AoC2.jar.orig backup and supports --uninstall.
"""
import argparse
import io
import os
import shutil
import struct
import sys
import zipfile
from pathlib import Path
from typing import Optional

def find_default_game_dir() -> Path:
    candidates = [
        Path.home() / ".steam/steam/steamapps/common/AoCII",
        Path.home() / ".local/share/Steam/steamapps/common/AoCII",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/AoCII",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


DEFAULT_GAME_DIR = find_default_game_dir()
LOADER_CLASS_PATH = "age/of/civilizations2/jakowski/lukasz/ModBridgeLoader.class"
HOOK_CLASS_PATH = "age/of/civilizations2/jakowski/lukasz/desktop/DesktopLinkHandler.class"


class CPBuilder:
    def __init__(self):
        self.entries = [None]
        self.map = {}

    def add(self, key, raw):
        if key in self.map:
            return self.map[key]
        idx = len(self.entries)
        self.entries.append(raw)
        self.map[key] = idx
        return idx

    def utf8(self, s):
        b = s.encode("utf-8")
        return self.add(("U", s), struct.pack(">BH", 1, len(b)) + b)

    def cls(self, name):
        return self.add(("C", name), struct.pack(">BH", 7, self.utf8(name)))

    def str_(self, s):
        return self.add(("S", s), struct.pack(">BH", 8, self.utf8(s)))

    def nat(self, name, desc):
        return self.add(("N", name, desc), struct.pack(">BHH", 12, self.utf8(name), self.utf8(desc)))

    def fieldref(self, c, name, desc):
        return self.add(("F", c, name, desc), struct.pack(">BHH", 9, self.cls(c), self.nat(name, desc)))

    def methodref(self, c, name, desc):
        return self.add(("M", c, name, desc), struct.pack(">BHH", 10, self.cls(c), self.nat(name, desc)))

    def imethodref(self, c, name, desc):
        return self.add(("I", c, name, desc), struct.pack(">BHH", 11, self.cls(c), self.nat(name, desc)))


def build_mod_bridge_loader_class() -> bytes:
    """Build Java 6 (major=50) bytecode for age.of.civilizations2.jakowski.lukasz.ModBridgeLoader."""
    cp = CPBuilder()
    cls_name = "age/of/civilizations2/jakowski/lukasz/ModBridgeLoader"
    this_c = cp.cls(cls_name)
    obj_c = cp.cls("java/lang/Object")
    runnable_c = cp.cls("java/lang/Runnable")
    thread_c = cp.cls("java/lang/Thread")
    sem_c = cp.cls("javax/script/ScriptEngineManager")
    fr_c = cp.cls("java/io/FileReader")
    thr_c = cp.cls("java/lang/Throwable")

    f_started = cp.fieldref(cls_name, "started", "Z")
    m_obj_init = cp.methodref("java/lang/Object", "<init>", "()V")
    m_self_init = cp.methodref(cls_name, "<init>", "()V")
    m_thread_init = cp.methodref("java/lang/Thread", "<init>", "(Ljava/lang/Runnable;Ljava/lang/String;)V")
    m_set_daemon = cp.methodref("java/lang/Thread", "setDaemon", "(Z)V")
    m_start = cp.methodref("java/lang/Thread", "start", "()V")
    m_sem_init = cp.methodref("javax/script/ScriptEngineManager", "<init>", "()V")
    m_get_eng = cp.methodref(
        "javax/script/ScriptEngineManager",
        "getEngineByName",
        "(Ljava/lang/String;)Ljavax/script/ScriptEngine;",
    )
    m_fr_init = cp.methodref("java/io/FileReader", "<init>", "(Ljava/lang/String;)V")
    m_eval = cp.imethodref("javax/script/ScriptEngine", "eval", "(Ljava/io/Reader;)Ljava/lang/Object;")
    m_print_st = cp.methodref("java/lang/Throwable", "printStackTrace", "()V")

    s_tname = cp.str_("AoH2-ModBridge")
    s_nashorn = cp.str_("nashorn")
    s_js = cp.str_("mod_bridge.js")

    u_code = cp.utf8("Code")
    u_smt = cp.utf8("StackMapTable")
    u_init = cp.utf8("<init>")
    u_v = cp.utf8("()V")
    u_boot = cp.utf8("boot")
    u_run = cp.utf8("run")
    u_started = cp.utf8("started")
    u_z = cp.utf8("Z")

    def code_attr(max_stack, max_locals, code, exc_table=b"", attrs=b""):
        body = struct.pack(">HHI", max_stack, max_locals, len(code)) + code
        body += struct.pack(">H", len(exc_table) // 8) + exc_table
        body += struct.pack(">H", 1 if attrs else 0) + attrs
        return struct.pack(">HI", u_code, len(body)) + body

    # <init>()V
    c_init = bytes([0x2A, 0xB7]) + struct.pack(">H", m_obj_init) + bytes([0xB1])
    a_init = code_attr(1, 1, c_init)

    # boot()V
    c_boot = (
        bytes([0xB2])
        + struct.pack(">H", f_started)
        + bytes([0x9A])
        + struct.pack(">h", 33)
        + bytes([0x04, 0xB3])
        + struct.pack(">H", f_started)
        + bytes([0xBB])
        + struct.pack(">H", thread_c)
        + bytes([0x59])
        + bytes([0xBB])
        + struct.pack(">H", this_c)
        + bytes([0x59, 0xB7])
        + struct.pack(">H", m_self_init)
        + bytes([0x12, s_tname])
        + bytes([0xB7])
        + struct.pack(">H", m_thread_init)
        + bytes([0x4B, 0x2A, 0x04, 0xB6])
        + struct.pack(">H", m_set_daemon)
        + bytes([0x2A, 0xB6])
        + struct.pack(">H", m_start)
        + bytes([0xB1])
    )
    smt_boot_data = struct.pack(">HB", 1, 36)
    a_boot = code_attr(5, 1, c_boot, attrs=struct.pack(">HI", u_smt, len(smt_boot_data)) + smt_boot_data)

    # run()V
    c_run = (
        bytes([0xBB])
        + struct.pack(">H", sem_c)
        + bytes([0x59, 0xB7])
        + struct.pack(">H", m_sem_init)
        + bytes([0x12, s_nashorn])
        + bytes([0xB6])
        + struct.pack(">H", m_get_eng)
        + bytes([0xBB])
        + struct.pack(">H", fr_c)
        + bytes([0x59, 0x12, s_js, 0xB7])
        + struct.pack(">H", m_fr_init)
        + bytes([0xB9])
        + struct.pack(">HBB", m_eval, 2, 0)
        + bytes([0x57, 0xA7])
        + struct.pack(">h", 8)
        + bytes([0x4C, 0x2B, 0xB6])
        + struct.pack(">H", m_print_st)
        + bytes([0xB1])
    )
    exc_run = struct.pack(">HHHH", 0, 27, 30, thr_c)
    smt_run_data = struct.pack(">HBBHB", 2, 64 + 30, 7, thr_c, 4)
    a_run = code_attr(
        4, 2, c_run, exc_table=exc_run, attrs=struct.pack(">HI", u_smt, len(smt_run_data)) + smt_run_data
    )

    out = bytearray()
    out += struct.pack(">IHHH", 0xCAFEBABE, 0, 50, len(cp.entries))
    for e in cp.entries[1:]:
        out += e
    out += struct.pack(">HHHH", 0x0021, this_c, obj_c, 1)
    out += struct.pack(">H", runnable_c)
    out += struct.pack(">H", 1)
    out += struct.pack(">HHHH", 0x004A, u_started, u_z, 0)
    out += struct.pack(">H", 3)
    out += struct.pack(">HHHH", 0x0001, u_init, u_v, 1) + a_init
    out += struct.pack(">HHHH", 0x0009, u_boot, u_v, 1) + a_boot
    out += struct.pack(">HHHH", 0x0001, u_run, u_v, 1) + a_run
    out += struct.pack(">H", 0)
    return bytes(out)


def patch_desktop_link_handler(class_bytes: bytes) -> bytes:
    """
    Inject `invokestatic ModBridgeLoader.boot()V` into DesktopLinkHandler.<init>()V
    right before `return`.
    """
    magic, minor, major, cp_count = struct.unpack(">IHHH", class_bytes[:10])
    pos = 10
    cp_raw = []
    cp_parsed = [None] * cp_count
    i = 1
    while i < cp_count:
        start = pos
        tag = class_bytes[pos]
        pos += 1
        if tag == 1:
            ln = struct.unpack(">H", class_bytes[pos : pos + 2])[0]
            pos += 2 + ln
            cp_parsed[i] = ("U", class_bytes[start + 3 : pos].decode("utf-8", errors="replace"))
        elif tag in (3, 4):
            pos += 4
        elif tag in (5, 6):
            pos += 8
            cp_raw.append(class_bytes[start:pos])
            i += 2
            continue
        elif tag in (7, 8, 16):
            pos += 2
        elif tag in (9, 10, 11, 12, 18):
            pos += 4
        elif tag == 15:
            pos += 3
        else:
            raise ValueError(f"Unsupported constant pool tag {tag}")
        cp_raw.append(class_bytes[start:pos])
        i += 1

    # Check if already patched
    for item in cp_parsed:
        if item and item[0] == "U" and "ModBridgeLoader" in item[1]:
            return class_bytes

    def add_cp(entry_bytes: bytes) -> int:
        nonlocal cp_count
        idx = cp_count
        cp_raw.append(entry_bytes)
        cp_count += 1
        return idx

    def add_utf8(s: str) -> int:
        b = s.encode("utf-8")
        return add_cp(struct.pack(">BH", 1, len(b)) + b)

    u_cls = add_utf8("age/of/civilizations2/jakowski/lukasz/ModBridgeLoader")
    c_loader = add_cp(struct.pack(">BH", 7, u_cls))
    u_boot = add_utf8("boot")
    u_desc = add_utf8("()V")
    nat_boot = add_cp(struct.pack(">BHH", 12, u_boot, u_desc))
    m_boot = add_cp(struct.pack(">BHH", 10, c_loader, nat_boot))

    rest = bytearray(class_bytes[pos:])
    rpos = 0
    access, this_c, super_c, iface_cnt = struct.unpack(">HHHH", rest[rpos : rpos + 8])
    rpos += 8 + 2 * iface_cnt
    fc = struct.unpack(">H", rest[rpos : rpos + 2])[0]
    rpos += 2
    for _ in range(fc):
        ac = struct.unpack(">H", rest[rpos + 6 : rpos + 8])[0]
        rpos += 8
        for _ in range(ac):
            al = struct.unpack(">I", rest[rpos + 2 : rpos + 6])[0]
            rpos += 6 + al

    mc = struct.unpack(">H", rest[rpos : rpos + 2])[0]
    rpos += 2
    patched_init = False
    for _ in range(mc):
        ma, mn, md, ac = struct.unpack(">HHHH", rest[rpos : rpos + 8])
        rpos += 8
        mname = cp_parsed[mn][1] if cp_parsed[mn] else ""
        mdesc = cp_parsed[md][1] if cp_parsed[md] else ""
        for _ in range(ac):
            an, al = struct.unpack(">HI", rest[rpos : rpos + 6])
            aname = cp_parsed[an][1] if cp_parsed[an] else ""
            attr_start = rpos + 6
            if mname == "<init>" and mdesc == "()V" and aname == "Code":
                max_stack, max_locals, code_len = struct.unpack(">HHI", rest[attr_start : attr_start + 8])
                code = bytes(rest[attr_start + 8 : attr_start + 8 + code_len])
                if code[-1] != 0xB1:
                    raise ValueError(f"Unexpected DesktopLinkHandler.<init> bytecode: {code.hex()}")
                new_code = code[:-1] + bytes([0xB8]) + struct.pack(">H", m_boot) + bytes([0xB1])
                delta = len(new_code) - len(code)  # +3

                # Rewrite sub-attributes inside Code (LocalVariableTable length += 3)
                sub_pos = attr_start + 8 + code_len
                exc_len = struct.unpack(">H", rest[sub_pos : sub_pos + 2])[0]
                sub_pos += 2 + exc_len * 8
                sub_ac = struct.unpack(">H", rest[sub_pos : sub_pos + 2])[0]
                sub_pos += 2
                sub_buf = bytearray()
                cur = sub_pos
                for _ in range(sub_ac):
                    san, sal = struct.unpack(">HI", rest[cur : cur + 6])
                    saname = cp_parsed[san][1] if cp_parsed[san] else ""
                    sdata = bytearray(rest[cur + 6 : cur + 6 + sal])
                    if saname == "LocalVariableTable":
                        lvt_n = struct.unpack(">H", sdata[:2])[0]
                        for j in range(lvt_n):
                            off = 2 + j * 10
                            sp, ln = struct.unpack(">HH", sdata[off : off + 4])
                            if sp == 0 and ln == code_len:
                                struct.pack_into(">H", sdata, off + 2, len(new_code))
                    sub_buf += struct.pack(">HI", san, len(sdata)) + sdata
                    cur += 6 + sal

                new_code_attr = (
                    struct.pack(">HHI", max(1, max_stack), max_locals, len(new_code))
                    + new_code
                    + bytes(rest[attr_start + 8 + code_len : sub_pos])
                    + bytes(sub_buf)
                )
                new_len = len(new_code_attr)
                rest[rpos + 2 : cur] = struct.pack(">I", new_len) + new_code_attr
                rpos = rpos + 6 + new_len
                patched_init = True
            else:
                rpos = attr_start + al

    if not patched_init:
        raise RuntimeError("Could not locate DesktopLinkHandler.<init>()V Code attribute")

    out = bytearray()
    out += struct.pack(">IHHH", magic, minor, major, cp_count)
    for entry in cp_raw:
        out += entry
    out += rest
    return bytes(out)


def _find_embedded_jar_offset(exe_bytes: bytes) -> Optional[int]:
    """Locate the start of an appended Launch4j JAR inside a Windows PE executable."""
    if len(exe_bytes) < 0x40 or exe_bytes[:2] != b"MZ":
        return None
    pe_off = struct.unpack("<I", exe_bytes[0x3C:0x40])[0]
    if pe_off + 24 > len(exe_bytes) or exe_bytes[pe_off : pe_off + 4] != b"PE\x00\x00":
        return None
    num_sec, = struct.unpack("<H", exe_bytes[pe_off + 6 : pe_off + 8])
    opt_sz, = struct.unpack("<H", exe_bytes[pe_off + 20 : pe_off + 22])
    sec_off = pe_off + 24 + opt_sz
    max_raw_end = 0
    for i in range(num_sec):
        s = exe_bytes[sec_off + i * 40 : sec_off + (i + 1) * 40]
        if len(s) < 40:
            break
        sz_raw, ptr_raw = struct.unpack("<II", s[16:24])
        max_raw_end = max(max_raw_end, ptr_raw + sz_raw)

    jar_off = exe_bytes.find(b"PK\x03\x04", max_raw_end)
    if jar_off < 0:
        return None
    eocd = exe_bytes.rfind(b"PK\x05\x06")
    if eocd < jar_off or eocd + 22 > len(exe_bytes):
        return None
    _, _, _, _, _, cd_size, cd_offset, _ = struct.unpack("<IHHHHIIH", exe_bytes[eocd : eocd + 22])
    if (eocd - cd_size) - cd_offset != jar_off:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(exe_bytes[jar_off:]), "r") as z:
            if HOOK_CLASS_PATH not in z.namelist():
                return None
    except zipfile.BadZipFile:
        return None
    return jar_off


def _write_patched_zip(zin: zipfile.ZipFile, zout: zipfile.ZipFile, loader_bytes: bytes) -> None:
    """Copy a game JAR into zout while injecting ModBridgeLoader and hooking DesktopLinkHandler."""
    for info in zin.infolist():
        if info.filename == LOADER_CLASS_PATH:
            continue
        data = zin.read(info.filename)
        if info.filename == HOOK_CLASS_PATH:
            data = patch_desktop_link_handler(data)
        zi = zipfile.ZipInfo(info.filename, info.date_time)
        zi.compress_type = info.compress_type
        zi.external_attr = info.external_attr
        zout.writestr(zi, data)
    zout.writestr(LOADER_CLASS_PATH, loader_bytes, compress_type=zipfile.ZIP_DEFLATED)


def _patch_standalone_jar(jar_path: Path, orig_path: Path, loader_bytes: bytes) -> None:
    if not orig_path.exists() or not _has_bridge_loader(jar_path):
        shutil.copy2(jar_path, orig_path)
        print(f"Backed up original JAR -> {orig_path}")

    tmp_jar = jar_path.with_name(f"{jar_path.name}.tmp")
    with zipfile.ZipFile(orig_path, "r") as zin, zipfile.ZipFile(tmp_jar, "w") as zout:
        _write_patched_zip(zin, zout, loader_bytes)
    shutil.copymode(orig_path, tmp_jar)
    os.replace(tmp_jar, jar_path)


def _patch_launch4j_exe(exe_path: Path, orig_path: Path, loader_bytes: bytes) -> bool:
    """Patch the Launch4j-embedded JAR inside AoC2.exe (used by Steam Proton on Linux)."""
    if not orig_path.exists() or not _has_bridge_loader(exe_path):
        raw_cur = exe_path.read_bytes()
        if _find_embedded_jar_offset(raw_cur) is None:
            return False
        shutil.copy2(exe_path, orig_path)
        print(f"Backed up original EXE -> {orig_path}")

    orig_bytes = orig_path.read_bytes()
    jar_off = _find_embedded_jar_offset(orig_bytes)
    if jar_off is None:
        return False

    pe_stub = orig_bytes[:jar_off]
    jar_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(orig_bytes[jar_off:]), "r") as zin, zipfile.ZipFile(jar_buf, "w") as zout:
        _write_patched_zip(zin, zout, loader_bytes)

    tmp_exe = exe_path.with_name(f"{exe_path.name}.tmp")
    tmp_exe.write_bytes(pe_stub + jar_buf.getvalue())
    shutil.copymode(orig_path, tmp_exe)
    os.replace(tmp_exe, exe_path)
    return True


def install(game_dir: Path):
    jar_path = game_dir / "AoC2.jar"
    jar_orig = game_dir / "AoC2.jar.orig"
    exe_path = game_dir / "AoC2.exe"
    exe_orig = game_dir / "AoC2.exe.orig"
    bridge_js_src = Path(__file__).resolve().parent / "mod_bridge.js"
    bridge_js_dst = game_dir / "mod_bridge.js"

    if not jar_path.exists() and not exe_path.exists():
        raise FileNotFoundError(f"Neither AoC2.jar nor AoC2.exe found in {game_dir}")

    loader_bytes = build_mod_bridge_loader_class()
    patched_targets = []

    if jar_path.exists():
        _patch_standalone_jar(jar_path, jar_orig, loader_bytes)
        patched_targets.append(str(jar_path))

    if exe_path.exists() and _patch_launch4j_exe(exe_path, exe_orig, loader_bytes):
        patched_targets.append(str(exe_path))

    if not patched_targets:
        raise RuntimeError(f"Could not find patchable AoH2 JAR data in {game_dir}")

    shutil.copy2(bridge_js_src, bridge_js_dst)
    print(f"Installed live mod bridge into {', '.join(patched_targets)} and {bridge_js_dst}")


def uninstall(game_dir: Path):
    for name in ("AoC2.jar", "AoC2.exe"):
        target = game_dir / name
        orig = game_dir / f"{name}.orig"
        if orig.exists():
            shutil.copy2(orig, target)
            print(f"Restored original {name} from {orig}")
        else:
            print(f"No {orig.name} backup found; {name} left untouched.")

    bridge_js_dst = game_dir / "mod_bridge.js"
    if bridge_js_dst.exists():
        bridge_js_dst.unlink()
        print(f"Removed {bridge_js_dst}")


def _has_bridge_loader(archive_path: Path) -> bool:
    if not archive_path.exists():
        return False
    try:
        with zipfile.ZipFile(archive_path, "r") as z:
            return LOADER_CLASS_PATH in z.namelist()
    except zipfile.BadZipFile:
        return False


def status(game_dir: Path):
    jar_path = game_dir / "AoC2.jar"
    jar_orig = game_dir / "AoC2.jar.orig"
    exe_path = game_dir / "AoC2.exe"
    exe_orig = game_dir / "AoC2.exe.orig"
    bridge_js_dst = game_dir / "mod_bridge.js"
    print(f"Game dir: {game_dir}")
    print(f"AoC2.jar backup exists: {jar_orig.exists()}")
    print(f"Bridge in AoC2.jar: {_has_bridge_loader(jar_path)}")
    print(f"AoC2.exe backup exists: {exe_orig.exists()}")
    print(f"Bridge in AoC2.exe: {_has_bridge_loader(exe_path)}")
    print(f"mod_bridge.js exists: {bridge_js_dst.exists()}")


def main():
    parser = argparse.ArgumentParser(description="AoH2 Live Mod Bridge JAR patcher")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--uninstall", action="store_true")
    group.add_argument("--status", action="store_true")
    args = parser.parse_args()

    if args.install:
        install(args.game_dir)
    elif args.uninstall:
        uninstall(args.game_dir)
    elif args.status:
        status(args.game_dir)


if __name__ == "__main__":
    main()
