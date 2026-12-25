"""Exact binary wire protocols matching upstream wesmar/wsa-next.

All structs are little-endian and byte-for-byte compatible with the C++23 headers
under src/*/Protocol.h in https://github.com/wesmar/wsa-next.
"""

from __future__ import annotations

import enum
import struct
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# All 16 vsock ports defined in upstream wesmar/wsa-next (ASCII fourcc codes)
# ---------------------------------------------------------------------------
PORT_BLUETOOTH = 0x57534254     # "WSBT" - H4 HCI Bluetooth bridge
PORT_FINGERPRINT = 0x57534650   # "WSFP" - Biometrics (Windows Hello / Linux auth)
PORT_ELEVATION = 0x57534556     # "WSEV" - Root elevation ('0', 'su', Magisk, KernelSU-Next)
PORT_REGISTRATION = 0x57535247  # "WSRG" - Google Play GSF ID registration
PORT_APK_INSTALL = 0x57534150   # "WSAP" - APK transfer/install helper
PORT_KEYMAP = 0x57534B4D        # "WSKM" - Keymapper touch & relative mouse
PORT_WIFI = 0x57535746          # "WSWF" - Wi-Fi link status & DNS
PORT_PROXY_CTRL = 0x57535058    # "WSPX" - HTTP proxy control channel
PORT_PROXY_DATA = 0x57535044    # "WSPD" - HTTP proxy data stream
PORT_NFC = 0x57534E46           # "WSNF" - NCI 2.0 NFC reader
PORT_USB = 0x57535542           # "WSUB" - USB/IP over vsock ("WSU1" preface)
PORT_RIL = 0x5753524C           # "WSRL" - Telephony AT-command RIL
PORT_MMS = 0x57534D4D           # "WSMM" - Telephony MMS relay
PORT_FOLDERS = 0x57534644       # "WSFD" - Shared folders control
PORT_PLAN9 = 0x57535039         # "WSP9" - Plan9 shared folder server
PORT_SHARE = 0x5753534D         # "WSSM" - Host <-> Android share intents
PORT_LOCK = 0x57534C4B          # "WSLK" - Screen lock synchronization
PORT_IDENTITY = 0x57534944      # "WSID" - Device identity
PORT_MEMORY = 0x57534D52        # "WSMR" - Memory reclaim hint

ALL_PORTS: dict[str, tuple[int, str]] = {
    "WSBT": (PORT_BLUETOOTH, "Bluetooth H4 HCI bridge"),
    "WSFP": (PORT_FINGERPRINT, "Biometrics / Host authentication bridge"),
    "WSEV": (PORT_ELEVATION, "Root elevation (0 / su / Magisk / KernelSU-Next)"),
    "WSRG": (PORT_REGISTRATION, "Google Play GSF ID registration"),
    "WSAP": (PORT_APK_INSTALL, "APK transfer & install channel"),
    "WSKM": (PORT_KEYMAP, "Keymapper multi-touch & relative mouse"),
    "WSWF": (PORT_WIFI, "Wi-Fi link status & DNS"),
    "WSPX": (PORT_PROXY_CTRL, "Host HTTP proxy control"),
    "WSPD": (PORT_PROXY_DATA, "Host HTTP proxy data relay"),
    "WSNF": (PORT_NFC, "NFC reader (PC/SC -> NCI 2.0)"),
    "WSUB": (PORT_USB, "USB/IP passthrough"),
    "WSRL": (PORT_RIL, "Telephony AT-command RIL"),
    "WSMM": (PORT_MMS, "Telephony MMS relay"),
    "WSFD": (PORT_FOLDERS, "Shared folders control"),
    "WSP9": (PORT_PLAN9, "Plan9 shared folder server"),
    "WSSM": (PORT_SHARE, "Host/Android share intent bridge"),
    "WSLK": (PORT_LOCK, "Screen lock synchronization"),
    "WSID": (PORT_IDENTITY, "Device identity bridge"),
    "WSMR": (PORT_MEMORY, "Memory return / reclaim hint"),
}


# ---------------------------------------------------------------------------
# WSFP: Biometrics protocol (src/biometrics/Protocol.h)
# ---------------------------------------------------------------------------
BIO_MAGIC = 0x50465357  # b"WSFP" as little-endian u32
BIO_MAX_PAYLOAD = 512
BIO_HEADER_STRUCT = struct.Struct("<IBBH")  # 8 bytes


class BioOp(enum.IntEnum):
    AUTHENTICATE = 3
    AVAILABILITY = 4
    CANCEL = 5
    SESSION = 6  # status: 0 = unlocked, 1 = locked


class BioStatus(enum.IntEnum):
    OK = 0
    VERIFIED = 1
    CANCELED = 2
    NOT_AVAILABLE = 3
    BUSY = 4
    FAILED = 5


def pack_bio_frame(op: int, status: int = 0, payload: bytes = b"") -> bytes:
    if len(payload) > BIO_MAX_PAYLOAD:
        raise ValueError(f"WSFP payload exceeds {BIO_MAX_PAYLOAD} bytes: {len(payload)}")
    return BIO_HEADER_STRUCT.pack(BIO_MAGIC, op, status, len(payload)) + payload


def unpack_bio_header(data: bytes) -> tuple[int, int, int]:
    if len(data) != BIO_HEADER_STRUCT.size:
        raise ValueError("WSFP header must be 8 bytes")
    magic, op, status, length = BIO_HEADER_STRUCT.unpack(data)
    if magic != BIO_MAGIC:
        raise ValueError(f"Bad WSFP magic: 0x{magic:08x}")
    if length > BIO_MAX_PAYLOAD:
        raise ValueError(f"WSFP payload too large: {length}")
    return op, status, length


# ---------------------------------------------------------------------------
# WSEV: Root Elevation protocol (src/biometrics/ElevationProtocol.h)
# ---------------------------------------------------------------------------
ELEV_MAGIC = 0x56455357  # b"WSEV" as little-endian u32
ELEV_MAX_PAYLOAD = 2048
ELEV_MAX_APK = 64 << 20
ELEV_HEADER_STRUCT = struct.Struct("<IBBH")  # 8 bytes


class ElevOp(enum.IntEnum):
    REQUEST = 1
    ANSWER = 2
    CANCEL = 3
    CONFIG = 4
    MAGISK_APK = 5
    KERNELSU_APK = 6


class ElevStatus(enum.IntEnum):
    GRANTED = 1
    DENIED = 2
    NOT_AVAILABLE = 3
    BUSY = 4


ELEV_CFG_SU = 0x01
ELEV_CFG_MAGISK = 0x02
ELEV_CFG_KERNELSU = 0x04
ELEV_CFG_KNOWS_KERNELSU = 0x40
ELEV_CFG_KNOWS_MAGISK = 0x80
ELEV_APK_STORED = 1
ELEV_APK_FAILED = 2


def pack_elev_frame(op: int, status: int = 0, payload: bytes = b"") -> bytes:
    if len(payload) > ELEV_MAX_PAYLOAD:
        raise ValueError(f"WSEV payload exceeds {ELEV_MAX_PAYLOAD} bytes: {len(payload)}")
    return ELEV_HEADER_STRUCT.pack(ELEV_MAGIC, op, status, len(payload)) + payload


def unpack_elev_header(data: bytes) -> tuple[int, int, int]:
    if len(data) != ELEV_HEADER_STRUCT.size:
        raise ValueError("WSEV header must be 8 bytes")
    magic, op, status, length = ELEV_HEADER_STRUCT.unpack(data)
    if magic != ELEV_MAGIC:
        raise ValueError(f"Bad WSEV magic: 0x{magic:08x}")
    if length > ELEV_MAX_PAYLOAD:
        raise ValueError(f"WSEV payload too large: {length}")
    return op, status, length


@dataclass
class ElevRequest:
    request_id: int
    uid: int
    packages: str
    command: str


def pack_elev_request(req: ElevRequest) -> bytes:
    pkg_b = req.packages.encode("utf-8")
    cmd_b = req.command.encode("utf-8")
    return struct.pack("<IIH", req.request_id, req.uid, len(pkg_b)) + pkg_b + struct.pack("<H", len(cmd_b)) + cmd_b


def unpack_elev_request(payload: bytes) -> ElevRequest:
    if len(payload) < 12:
        raise ValueError("WSEV request payload too short")
    req_id, uid, pkg_len = struct.unpack_from("<IIH", payload, 0)
    offset = 10
    if offset + pkg_len + 2 > len(payload):
        raise ValueError("WSEV request truncated at packages")
    packages = payload[offset : offset + pkg_len].decode("utf-8", errors="replace")
    offset += pkg_len
    (cmd_len,) = struct.unpack_from("<H", payload, offset)
    offset += 2
    if offset + cmd_len > len(payload):
        raise ValueError("WSEV request truncated at command")
    command = payload[offset : offset + cmd_len].decode("utf-8", errors="replace")
    return ElevRequest(request_id=req_id, uid=uid, packages=packages, command=command)


# ---------------------------------------------------------------------------
# WSRG: Google Play Registration protocol (src/host/Registration.cpp)
# ---------------------------------------------------------------------------
REG_MAGIC = b"RGID"
REG_REPLY_SHOWN = b"S"
REG_REPLY_DONE_BEFORE = b"O"
REG_REPLY_NO_UI = b"N"
REG_MAX_ID_LEN = 20


def pack_reg_message(android_id: str) -> bytes:
    raw = android_id.encode("ascii")
    if not (1 <= len(raw) <= REG_MAX_ID_LEN) or not raw.isdigit():
        raise ValueError(f"Invalid GSF android_id: {android_id!r}")
    return REG_MAGIC + bytes([len(raw)]) + raw


# ---------------------------------------------------------------------------
# WSKM: Keymapper Touch & Mouse protocol (src/keymap/TouchProtocol.h)
# ---------------------------------------------------------------------------
KM_MAGIC = 0x4D4B5357  # b"WSKM" as little-endian u32
KM_VERSION = 3
KM_SLOTS = 10
KM_MAX_COORD = 0xFFFF
KM_MAX_PACKAGE = 91
KM_MAX_PAYLOAD = 96

KM_FRAME_STRUCT = struct.Struct("<IBBH")         # 8 bytes
KM_CONTACT_STRUCT = struct.Struct("<BBHHH")      # 8 bytes
KM_HELLO_STRUCT = struct.Struct("<IB3s")         # 8 bytes
KM_MOUSE_STRUCT = struct.Struct("<hhbbBB")       # 8 bytes

KM_FLAG_DOWN = 0x01
KM_MOUSE_LEFT = 0x01
KM_MOUSE_RIGHT = 0x02
KM_MOUSE_MIDDLE = 0x04
KM_MOUSE_BACK = 0x08
KM_MOUSE_FORWARD = 0x10


class KmOp(enum.IntEnum):
    HELLO = 1
    CONTACTS = 2
    RELEASE = 3
    TARGET = 4
    MOUSE_DEVICE = 5
    MOUSE = 6
    CAPTURE = 7


@dataclass
class TouchContact:
    slot: int
    down: bool
    x: int  # 0..65535
    y: int  # 0..65535

    def pack(self) -> bytes:
        clamped_x = max(0, min(KM_MAX_COORD, int(self.x)))
        clamped_y = max(0, min(KM_MAX_COORD, int(self.y)))
        flags = KM_FLAG_DOWN if self.down else 0
        return KM_CONTACT_STRUCT.pack(self.slot & 0xFF, flags, clamped_x, clamped_y, 0)


def pack_km_frame(op: int, count: int = 0, payload: bytes = b"") -> bytes:
    if len(payload) > KM_MAX_PAYLOAD:
        raise ValueError(f"WSKM payload exceeds {KM_MAX_PAYLOAD} bytes: {len(payload)}")
    return KM_FRAME_STRUCT.pack(KM_MAGIC, op, count, len(payload)) + payload


def unpack_km_header(data: bytes) -> tuple[int, int, int]:
    if len(data) != KM_FRAME_STRUCT.size:
        raise ValueError("WSKM header must be 8 bytes")
    magic, op, count, length = KM_FRAME_STRUCT.unpack(data)
    if magic != KM_MAGIC:
        raise ValueError(f"Bad WSKM magic: 0x{magic:08x}")
    if length > KM_MAX_PAYLOAD:
        raise ValueError(f"WSKM payload too large: {length}")
    return op, count, length


def pack_km_contacts(contacts: list[TouchContact]) -> bytes:
    if len(contacts) > KM_SLOTS:
        raise ValueError(f"At most {KM_SLOTS} simultaneous touch contacts allowed")
    payload = b"".join(c.pack() for c in contacts)
    return pack_km_frame(KmOp.CONTACTS, count=len(contacts), payload=payload)


def pack_km_mouse(
    dx: int = 0,
    dy: int = 0,
    wheel: int = 0,
    hwheel: int = 0,
    buttons: int = 0,
) -> bytes:
    payload = KM_MOUSE_STRUCT.pack(
        max(-32768, min(32767, dx)),
        max(-32768, min(32767, dy)),
        max(-128, min(127, wheel)),
        max(-128, min(127, hwheel)),
        buttons & 0xFF,
        0,
    )
    return pack_km_frame(KmOp.MOUSE, count=1, payload=payload)


# ---------------------------------------------------------------------------
# WSWF: Wi-Fi status & DNS protocol (src/wifi/Protocol.h)
# ---------------------------------------------------------------------------
WIFI_MAGIC = 0x46575357  # b"WSWF" as little-endian u32
WIFI_VERSION = 2
WIFI_MAX_PAYLOAD = 1 << 20
WIFI_MAX_NAMESERVERS = 3
WIFI_HEADER_STRUCT = struct.Struct("<IHHI")  # 12 bytes
WIFI_CONN_PREFIX = struct.Struct("<iIIIB32s")  # 49 bytes (rssi, freq, mbps, standard, ssidLen, ssid[32])


class WifiType(enum.IntEnum):
    CONNECTION = 1
    SCAN = 2
    SCAN_REQUEST = 3
    SCAN_FAILED = 4
    NAME_SERVERS = 5
    NETWORK_READY = 6


def pack_wifi_frame(msg_type: int, payload: bytes = b"", version: int = WIFI_VERSION) -> bytes:
    if len(payload) > WIFI_MAX_PAYLOAD:
        raise ValueError(f"WSWF payload too large: {len(payload)}")
    return WIFI_HEADER_STRUCT.pack(WIFI_MAGIC, msg_type, version, len(payload)) + payload


def unpack_wifi_header(data: bytes) -> tuple[int, int, int]:
    if len(data) != WIFI_HEADER_STRUCT.size:
        raise ValueError("WSWF header must be 12 bytes")
    magic, msg_type, version, length = WIFI_HEADER_STRUCT.unpack(data)
    if magic != WIFI_MAGIC:
        raise ValueError(f"Bad WSWF magic: 0x{magic:08x}")
    if length > WIFI_MAX_PAYLOAD:
        raise ValueError(f"WSWF payload too large: {length}")
    return msg_type, version, length


def pack_wifi_connection(
    ssid: str,
    rssi: int = -50,
    frequency_mhz: int = 5180,
    link_mbps: int = 866,
    standard: int = 6,
) -> bytes:
    raw = ssid.encode("utf-8")[:32]
    padded = raw.ljust(32, b"\x00")
    payload = WIFI_CONN_PREFIX.pack(rssi, frequency_mhz, link_mbps, standard, len(raw), padded)
    return pack_wifi_frame(WifiType.CONNECTION, payload)


# ---------------------------------------------------------------------------
# WSPX / WSPD: HTTP Proxy protocol (src/proxy/Protocol.h)
# ---------------------------------------------------------------------------
PROXY_MAGIC = 0x58505357       # b"WSPX" as little-endian u32
PROXY_DATA_MAGIC = 0x44505357  # b"WSPD" as little-endian u32
PROXY_VERSION = 1
PROXY_LOCAL_PORT = 41080
PROXY_HEADER_STRUCT = struct.Struct("<IHHI")  # 12 bytes
PROXY_CONFIG_STRUCT = struct.Struct("<B3s")   # 4 bytes
PROXY_DATA_HELLO = struct.Struct("<II")       # 8 bytes


class ProxyType(enum.IntEnum):
    CONFIG = 1
    OPEN = 2


def pack_proxy_config(enabled: bool) -> bytes:
    payload = PROXY_CONFIG_STRUCT.pack(1 if enabled else 0, b"\x00\x00\x00")
    return PROXY_HEADER_STRUCT.pack(PROXY_MAGIC, ProxyType.CONFIG, PROXY_VERSION, len(payload)) + payload


def unpack_proxy_header(data: bytes) -> tuple[int, int, int]:
    if len(data) != PROXY_HEADER_STRUCT.size:
        raise ValueError("WSPX header must be 12 bytes")
    magic, msg_type, version, length = PROXY_HEADER_STRUCT.unpack(data)
    if magic != PROXY_MAGIC:
        raise ValueError(f"Bad WSPX magic: 0x{magic:08x}")
    return msg_type, version, length
