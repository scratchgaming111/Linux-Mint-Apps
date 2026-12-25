// WSA-Next Linux — C++23 wire protocol headers matching upstream wesmar/wsa-next.
// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>

namespace wnl::proto {

// vsock fourcc ports (identical to upstream wesmar/wsa-next)
inline constexpr std::uint32_t kPortBluetooth = 0x57534254;     // WSBT
inline constexpr std::uint32_t kPortFingerprint = 0x57534650;   // WSFP
inline constexpr std::uint32_t kPortElevation = 0x57534556;     // WSEV
inline constexpr std::uint32_t kPortRegistration = 0x57535247;  // WSRG
inline constexpr std::uint32_t kPortApkInstall = 0x57534150;    // WSAP
inline constexpr std::uint32_t kPortKeymap = 0x57534B4D;        // WSKM
inline constexpr std::uint32_t kPortWifi = 0x57535746;          // WSWF
inline constexpr std::uint32_t kPortProxyCtrl = 0x57535058;     // WSPX
inline constexpr std::uint32_t kPortProxyData = 0x57535044;     // WSPD
inline constexpr std::uint32_t kPortNfc = 0x57534E46;           // WSNF
inline constexpr std::uint32_t kPortUsb = 0x57535542;           // WSUB
inline constexpr std::uint32_t kPortRil = 0x5753524C;           // WSRL
inline constexpr std::uint32_t kPortMms = 0x57534D4D;           // WSMM
inline constexpr std::uint32_t kPortFolders = 0x57534644;       // WSFD
inline constexpr std::uint32_t kPortPlan9 = 0x57535039;         // WSP9
inline constexpr std::uint32_t kPortShare = 0x5753534D;         // WSSM
inline constexpr std::uint32_t kPortLock = 0x57534C4B;          // WSLK
inline constexpr std::uint32_t kPortIdentity = 0x57534944;      // WSID
inline constexpr std::uint32_t kPortMemory = 0x57534D52;        // WSMR

// WSFP: Biometrics (src/biometrics/Protocol.h)
inline constexpr std::uint32_t kBioMagic = 0x50465357;
struct BioHeader {
    std::uint32_t magic = kBioMagic;
    std::uint8_t op = 0;
    std::uint8_t status = 0;
    std::uint16_t payload_len = 0;
};
static_assert(sizeof(BioHeader) == 8);

// WSEV: Elevation (src/biometrics/ElevationProtocol.h)
inline constexpr std::uint32_t kElevMagic = 0x56455357;
struct ElevHeader {
    std::uint32_t magic = kElevMagic;
    std::uint8_t op = 0;
    std::uint8_t status = 0;
    std::uint16_t payload_len = 0;
};
static_assert(sizeof(ElevHeader) == 8);

// WSKM: Keymap touch & mouse (src/keymap/TouchProtocol.h)
inline constexpr std::uint32_t kKmMagic = 0x4D4B5357;
inline constexpr std::uint32_t kKmVersion = 3;
struct KmFrame {
    std::uint32_t magic = kKmMagic;
    std::uint8_t op = 0;
    std::uint8_t count = 0;
    std::uint16_t length = 0;
};
struct KmContact {
    std::uint8_t slot = 0;
    std::uint8_t flags = 0;
    std::uint16_t x = 0;
    std::uint16_t y = 0;
    std::uint16_t reserved = 0;
};
struct KmHelloAnswer {
    std::uint32_t version = kKmVersion;
    std::uint8_t slots = 10;
    std::uint8_t reserved[3]{};
};
struct KmMouseReport {
    std::int16_t dx = 0;
    std::int16_t dy = 0;
    std::int8_t wheel = 0;
    std::int8_t hwheel = 0;
    std::uint8_t buttons = 0;
    std::uint8_t reserved = 0;
};
static_assert(sizeof(KmFrame) == 8);
static_assert(sizeof(KmContact) == 8);
static_assert(sizeof(KmHelloAnswer) == 8);
static_assert(sizeof(KmMouseReport) == 8);

// WSWF: Wi-Fi (src/wifi/Protocol.h)
inline constexpr std::uint32_t kWifiMagic = 0x46575357;
struct WifiHeader {
    std::uint32_t magic = kWifiMagic;
    std::uint16_t type = 0;
    std::uint16_t version = 2;
    std::uint32_t length = 0;
};
static_assert(sizeof(WifiHeader) == 12);

// WSPX / WSPD: Proxy (src/proxy/Protocol.h)
inline constexpr std::uint32_t kProxyMagic = 0x58505357;
inline constexpr std::uint32_t kProxyDataMagic = 0x44505357;
struct ProxyHeader {
    std::uint32_t magic = kProxyMagic;
    std::uint16_t type = 0;
    std::uint16_t version = 1;
    std::uint32_t length = 0;
};
struct ProxyConfig {
    std::uint8_t enabled = 0;
    std::uint8_t reserved[3]{};
};
struct ProxyDataHello {
    std::uint32_t magic = kProxyDataMagic;
    std::uint32_t id = 0;
};
static_assert(sizeof(ProxyHeader) == 12);
static_assert(sizeof(ProxyConfig) == 4);
static_assert(sizeof(ProxyDataHello) == 8);

}  // namespace wnl::proto
