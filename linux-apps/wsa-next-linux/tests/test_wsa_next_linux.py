"""Comprehensive test suite for WSA-Next Linux."""

from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from wsa_next_linux.apk import inspect_apk
from wsa_next_linux.backend_detect import detect_host
from wsa_next_linux.backends import QemuKvmBackend
from wsa_next_linux.bridges.biometrics import LinuxAuthenticator
from wsa_next_linux.bridges.host import BridgeHost
from wsa_next_linux.bridges.keymap import KeymapClientSession, serve_keymap_server_mock
from wsa_next_linux.bridges.transport import connect_guest_socket, recv_exact
from wsa_next_linux.cli import main as cli_main
from wsa_next_linux.config import Settings
from wsa_next_linux.core.backup import create_backup, list_backups, restore_backup, verify_backup
from wsa_next_linux.core.keymap_profiles import KeyBinding, KeymapProfile, load_profile, save_profile
from wsa_next_linux.desktop_integration import (
    create_app_shortcut,
    list_app_shortcuts,
    remove_app_shortcut,
)
from wsa_next_linux.manifest import parse_manifest, safe_target
from wsa_next_linux.protocols import (
    BIO_HEADER_STRUCT,
    ELEV_CFG_KERNELSU,
    ELEV_CFG_KNOWS_KERNELSU,
    ELEV_CFG_KNOWS_MAGISK,
    ELEV_CFG_MAGISK,
    ELEV_CFG_SU,
    ELEV_HEADER_STRUCT,
    KM_VERSION,
    PORT_ELEVATION,
    PORT_FINGERPRINT,
    PORT_PROXY_CTRL,
    PORT_REGISTRATION,
    PORT_WIFI,
    PROXY_HEADER_STRUCT,
    WIFI_HEADER_STRUCT,
    BioOp,
    BioStatus,
    ElevOp,
    ElevRequest,
    ElevStatus,
    TouchContact,
    WifiType,
    pack_bio_frame,
    pack_elev_frame,
    pack_elev_request,
    pack_km_contacts,
    pack_km_mouse,
    pack_proxy_config,
    pack_reg_message,
    pack_wifi_connection,
    unpack_bio_header,
    unpack_elev_header,
    unpack_elev_request,
    unpack_km_header,
    unpack_proxy_header,
    unpack_wifi_header,
)


def _build_minimal_axml(package: str, version_name: str, label: str) -> bytes:
    """Construct a valid minimal Android Binary XML (AXML) document for testing."""
    strings = ["manifest", "package", "versionName", "application", "label", package, version_name, label]
    # String pool (UTF-16LE)
    offsets = []
    str_blob = bytearray()
    for s in strings:
        offsets.append(len(str_blob))
        enc = s.encode("utf-16le")
        str_blob.extend(struct.pack("<H", len(s)))
        str_blob.extend(enc)
        str_blob.extend(b"\x00\x00")
    while len(str_blob) % 4:
        str_blob.append(0)

    sp_header_size = 28
    strings_start = sp_header_size + len(strings) * 4
    sp_size = strings_start + len(str_blob)
    sp = (
        struct.pack("<HHIIIIII", 0x0001, sp_header_size, sp_size, len(strings), 0, 0, strings_start, 0)
        + b"".join(struct.pack("<I", o) for o in offsets)
        + bytes(str_blob)
    )

    def make_start(elem_idx: int, attrs: list[tuple[int, int]]) -> bytes:
        attr_bytes = bytearray()
        for name_idx, val_idx in attrs:
            attr_bytes.extend(
                struct.pack("<IIIHBBI", 0xFFFFFFFF, name_idx, val_idx, 8, 0, 0x03, val_idx)
            )
        chunk_size = 36 + len(attr_bytes)
        return (
            struct.pack("<HHIIIII", 0x0102, 16, chunk_size, 1, 0xFFFFFFFF, 0xFFFFFFFF, elem_idx)
            + struct.pack("<HHHHHH", 20, 20, len(attrs), 0, 0, 0)
            + bytes(attr_bytes)
        )

    def make_end(elem_idx: int) -> bytes:
        return struct.pack("<HHIIIII", 0x0103, 16, 24, 1, 0xFFFFFFFF, 0xFFFFFFFF, elem_idx)

    body = (
        sp
        + make_start(0, [(1, 5), (2, 6)])
        + make_start(3, [(4, 7)])
        + make_end(3)
        + make_end(0)
    )
    return struct.pack("<HHI", 0x0003, 8, 8 + len(body)) + body


class ProtocolTests(unittest.TestCase):
    def test_bio_roundtrip(self) -> None:
        frame = pack_bio_frame(BioOp.AUTHENTICATE, BioStatus.OK, b"Unlock")
        op, status, length = unpack_bio_header(frame[: BIO_HEADER_STRUCT.size])
        self.assertEqual(op, BioOp.AUTHENTICATE)
        self.assertEqual(status, BioStatus.OK)
        self.assertEqual(frame[BIO_HEADER_STRUCT.size :], b"Unlock")
        self.assertEqual(length, 6)

    def test_elev_roundtrip(self) -> None:
        req = ElevRequest(request_id=42, uid=10123, packages="com.termux", command="id")
        raw = pack_elev_request(req)
        frame = pack_elev_frame(ElevOp.REQUEST, 0, raw)
        op, _st, length = unpack_elev_header(frame[: ELEV_HEADER_STRUCT.size])
        self.assertEqual(op, ElevOp.REQUEST)
        parsed = unpack_elev_request(frame[ELEV_HEADER_STRUCT.size : ELEV_HEADER_STRUCT.size + length])
        self.assertEqual(parsed, req)

    def test_keymap_wifi_proxy_reg(self) -> None:
        cframe = pack_km_contacts([TouchContact(slot=0, down=True, x=1234, y=5678)])
        op, count, length = unpack_km_header(cframe[:8])
        self.assertEqual((op, count, length), (2, 1, 8))

        mframe = pack_km_mouse(dx=10, dy=-5, wheel=1, buttons=1)
        op, count, length = unpack_km_header(mframe[:8])
        self.assertEqual((op, count, length), (6, 1, 8))

        wframe = pack_wifi_connection("HomeNet", rssi=-48, frequency_mhz=5180, link_mbps=866, standard=6)
        mtype, ver, wlen = unpack_wifi_header(wframe[: WIFI_HEADER_STRUCT.size])
        self.assertEqual((mtype, ver, wlen), (WifiType.CONNECTION, 2, 49))

        pframe = pack_proxy_config(True)
        ptype, pver, plen = unpack_proxy_header(pframe[: PROXY_HEADER_STRUCT.size])
        self.assertEqual((ptype, pver, plen), (1, 1, 4))

        self.assertEqual(pack_reg_message("1234567890"), b"RGID\x0a1234567890")
        with self.assertRaises(ValueError):
            pack_reg_message("not-digits")


class ManifestTests(unittest.TestCase):
    def test_parse_valid_and_nogapps(self) -> None:
        sha = "a" * 64
        ng_sha = "b" * 64
        sample = {
            "format": 1,
            "name": "WSA-Next",
            "version": "15.0.test",
            "android": "Android 15",
            "arch": "x64",
            "kernelsu": {"tag": "v3.4.2", "version": 33355},
            "noGapps": {
                "components": [
                    {
                        "id": "product",
                        "kind": "disk",
                        "target": "product.vhdx",
                        "url": "product-nogapps.vhdx.zst",
                        "packedSize": 100,
                        "packedSha256": ng_sha,
                        "size": 200,
                        "sha256": ng_sha,
                    }
                ]
            },
            "components": [
                {
                    "id": "product",
                    "kind": "disk",
                    "target": "product.vhdx",
                    "url": "product.vhdx.zst",
                    "packedSize": 500,
                    "packedSha256": sha,
                    "size": 1000,
                    "sha256": sha,
                },
                {
                    "id": "windows",
                    "kind": "archive",
                    "target": ".",
                    "url": "windows.tar.zst",
                    "packedSize": 50,
                    "packedSha256": sha,
                    "size": 100,
                },
            ],
        }
        m = parse_manifest(json.dumps(sample), "https://example.com/rel/manifest.json", allow_other_arch=True)
        self.assertTrue(m.has_nogapps())
        self.assertEqual(m.kernelsu.tag, "v3.4.2")
        linux_gp = m.components_for(no_gapps=False, linux_only=True)
        linux_ng = m.components_for(no_gapps=True, linux_only=True)
        self.assertEqual(len(linux_gp), 1)
        self.assertEqual(linux_gp[0].packed_size, 500)
        self.assertEqual(linux_ng[0].packed_size, 100)
        self.assertEqual(linux_ng[0].url, "https://example.com/rel/product-nogapps.vhdx.zst")

    def test_safe_target(self) -> None:
        self.assertTrue(safe_target("Tools/kernel"))
        self.assertTrue(safe_target(".", allow_dot=True))
        self.assertFalse(safe_target("../evil"))
        self.assertFalse(safe_target("/etc/passwd"))
        self.assertFalse(safe_target("C:\\Windows\\x"))
        self.assertFalse(safe_target("CON.txt"))


class BridgeIntegrationTests(unittest.TestCase):
    def test_unix_bridge_host_and_cpp_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sock_dir = Path(td)
            settings = Settings(
                bridge_transport="unix",
                bridge_socket_dir=str(sock_dir),
                biometrics_enabled=True,
                biometrics_backend="deny",
                elevation_enabled=True,
                elevation_su_enabled=True,
                magisk_enabled=True,
                bridge_registration_enabled=True,
                bridge_wifi_enabled=True,
                bridge_proxy_enabled=True,
            )
            host = BridgeHost(settings)
            started = host.start()
            self.assertEqual(len(started), 5)
            try:
                # 1. WSFP biometrics
                with connect_guest_socket("unix", PORT_FINGERPRINT, socket_dir=sock_dir, name="wsfp") as s:
                    hdr = recv_exact(s, BIO_HEADER_STRUCT.size)
                    op, status, _ = unpack_bio_header(hdr)
                    self.assertEqual(op, BioOp.AVAILABILITY)
                    self.assertEqual(status, BioStatus.NOT_AVAILABLE)

                # 2. Cross-check with native C++23 binary if built
                cpp_bin = Path(__file__).resolve().parents[1] / "native" / "wsa-vsock-tool"
                if cpp_bin.is_file():
                    proc = subprocess.run(
                        [str(cpp_bin), "check-bio-unix", str(sock_dir / "wsfp.sock")],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertIn("WSFP OK", proc.stdout)

                # 3. WSEV elevation
                with connect_guest_socket("unix", PORT_ELEVATION, socket_dir=sock_dir, name="wsev") as s:
                    hdr = recv_exact(s, ELEV_HEADER_STRUCT.size)
                    op, flags, _ = unpack_elev_header(hdr)
                    self.assertEqual(op, ElevOp.CONFIG)
                    self.assertTrue(flags & ELEV_CFG_SU)
                    self.assertTrue(flags & ELEV_CFG_MAGISK)
                    self.assertTrue(flags & ELEV_CFG_KNOWS_MAGISK)
                    self.assertTrue(flags & ELEV_CFG_KNOWS_KERNELSU)
                    self.assertFalse(flags & ELEV_CFG_KERNELSU)

                # 4. WSRG registration
                with connect_guest_socket("unix", PORT_REGISTRATION, socket_dir=sock_dir, name="wsrg") as s:
                    s.sendall(pack_reg_message("9876543210123456"))
                    reply = recv_exact(s, 1)
                    self.assertIn(reply, (b"S", b"O", b"N"))

                # 5. WSWF wifi
                with connect_guest_socket("unix", PORT_WIFI, socket_dir=sock_dir, name="wswf") as s:
                    hdr = recv_exact(s, WIFI_HEADER_STRUCT.size)
                    mtype, ver, _ = unpack_wifi_header(hdr)
                    self.assertEqual(mtype, WifiType.NETWORK_READY)
                    self.assertEqual(ver, 2)

                # 6. WSPX proxy
                with connect_guest_socket("unix", PORT_PROXY_CTRL, socket_dir=sock_dir, name="wspx") as s:
                    hdr = recv_exact(s, PROXY_HEADER_STRUCT.size)
                    mtype, pver, plen = unpack_proxy_header(hdr)
                    self.assertEqual((mtype, pver, plen), (1, 1, 4))
            finally:
                host.stop()

    def test_keymap_client_server_loopback(self) -> None:
        a, b = socket.socketpair()
        try:
            result: dict[str, int] = {}

            def server():
                nonlocal result
                with b:
                    result = serve_keymap_server_mock(b)

            t = threading.Thread(target=server, daemon=True)
            t.start()
            with a:
                client = KeymapClientSession(a)
                ver, slots = client.hello()
                self.assertEqual(ver, KM_VERSION)
                self.assertEqual(slots, 10)
                client.send_contacts([TouchContact(slot=0, down=True, x=100, y=200)])
                client.send_mouse(dx=5, dy=-3, buttons=1)
                client.release_all()
            t.join(timeout=2)
            self.assertEqual(result["hello"], 1)
            self.assertEqual(result["contacts"], 1)
            self.assertEqual(result["mouse"], 1)
            self.assertEqual(result["release"], 1)
        finally:
            pass


class ApkDesktopBackupTests(unittest.TestCase):
    def test_apk_axml_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            axml = _build_minimal_axml("com.example.demo", "1.2.3", "Demo App")
            with zipfile.ZipFile(apk, "w") as zf:
                zf.writestr("AndroidManifest.xml", axml)
                zf.writestr("classes.dex", b"dex\n035\x00")
                zf.writestr("lib/x86_64/libdemo.so", b"\x7fELF")
                zf.writestr("res/mipmap-xxhdpi/ic_launcher.png", b"\x89PNG\r\n\x1a\n")
            info = inspect_apk(apk)
            self.assertEqual(info.package, "com.example.demo")
            self.assertEqual(info.version_name, "1.2.3")
            self.assertEqual(info.display_name, "Demo App")
            self.assertEqual(info.abis, ["x86_64"])
            self.assertEqual(info.dex_count, 1)
            self.assertIn("ic_launcher.png", info.icon_entry)

    def test_desktop_shortcuts_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            apps_dir = Path(td) / "applications"
            icons_dir = Path(td) / "icons"
            sc = create_app_shortcut(
                "com.example.demo",
                "Demo App",
                apps_dir=apps_dir,
                icons_dir=icons_dir,
            )
            self.assertTrue(sc.desktop_file.is_file())
            listed = list_app_shortcuts(apps_dir=apps_dir)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].package, "com.example.demo")
            self.assertTrue(remove_app_shortcut("com.example.demo", apps_dir=apps_dir))
            self.assertEqual(list_app_shortcuts(apps_dir=apps_dir), [])

    def test_backup_create_verify_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            install_dir = Path(td) / "install"
            backup_dir = Path(td) / "backups"
            restore_dir = Path(td) / "restored"
            install_dir.mkdir()
            (install_dir / "userdata.img").write_bytes(b"ANDROID_USERDATA_TEST" * 16)
            (install_dir / "wsa-next-linux.json").write_text('{"version":"15.0"}\n', encoding="utf-8")

            info = create_backup(install_dir, backup_dir, label="unit")
            self.assertTrue(info.archive.is_file())
            self.assertEqual(len(list_backups(backup_dir)), 1)
            ok, msg = verify_backup(info.archive)
            self.assertTrue(ok, msg)
            restore_backup(info.archive, restore_dir)
            self.assertEqual(
                (restore_dir / "userdata.img").read_bytes(),
                (install_dir / "userdata.img").read_bytes(),
            )


class BackendKeymapCliTests(unittest.TestCase):
    def test_qemu_command_builder(self) -> None:
        s = Settings(vm_memory_mb=6144, vm_cpus=6, vm_cid=5)
        cmd = QemuKvmBackend(s).build_command()
        joined = " ".join(cmd)
        self.assertIn("-m 6144", joined)
        self.assertIn("-smp 6", joined)
        if Path("/dev/vhost-vsock").exists():
            self.assertIn("vhost-vsock-pci,guest-cid=5", joined)

    def test_keymap_save_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "custom.json"
            prof = KeymapProfile(
                name="custom",
                description="test profile",
                mouse_capture=True,
                bindings=[KeyBinding("space", 1, 0.5, 0.5, "Center Tap")],
            )
            save_profile(prof, path)
            loaded = load_profile(path)
            self.assertEqual(loaded.name, "custom")
            self.assertEqual(loaded.bindings[0].to_contact(down=True).x, 32768)

    def test_host_detect_and_cli(self) -> None:
        caps = detect_host()
        self.assertGreaterEqual(caps.cpu_count, 1)
        self.assertEqual(cli_main(["ports"]), 0)
        self.assertEqual(cli_main(["doctor"]), 0)
        self.assertEqual(cli_main(["status"]), 0)
        self.assertEqual(cli_main(["keymap", "list"]), 0)
        self.assertEqual(cli_main(["vm", "command"]), 0)

    def test_gui_offscreen_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from wsa_next_linux.gui.apk_dialog import ApkInstallDialog
        from wsa_next_linux.gui.main_window import MainWindow
        from wsa_next_linux.gui.theme import DARK_STYLESHEET
        from wsa_next_linux.desktop_integration import register_apk_file_handler

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(DARK_STYLESHEET)
        win = MainWindow()
        self.assertEqual(win.stack.count(), 7)
        self.assertTrue(win.acceptDrops())
        win.close()

        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "doubleclick.apk"
            axml = _build_minimal_axml("com.example.click", "2.0.0", "Click App")
            with zipfile.ZipFile(apk, "w") as zf:
                zf.writestr("AndroidManifest.xml", axml)
            dlg = ApkInstallDialog(apk)
            self.assertEqual(dlg.name_label.text(), "Click App")
            self.assertEqual(dlg.pkg_label.text(), "com.example.click")
            dlg.close()

            ok, handler_path, _msg = register_apk_file_handler(
                apps_dir=Path(td) / "applications",
                set_default=False,
            )
            self.assertTrue(ok)
            self.assertIn("open-apk %f", handler_path.read_text(encoding="utf-8"))
            self.assertIn("application/vnd.android.package-archive", handler_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
