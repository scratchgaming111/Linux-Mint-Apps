// WSA-Next Linux — C++23 AF_VSOCK & wire protocol verifier / probe tool.
// Compile: g++ -std=c++23 -O2 -Wall -Wextra -o wsa-vsock-tool wsa_vsock_tool.cpp
// SPDX-License-Identifier: MIT
#include "protocols.hpp"

#include <cstring>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <string>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <linux/vm_sockets.h>

namespace {

int print_selftest() {
    std::cout << "WSA-Next Linux C++23 protocol selftest\n"
              << "  BioHeader:      " << sizeof(wnl::proto::BioHeader) << " bytes (magic 0x"
              << std::hex << std::uppercase << wnl::proto::kBioMagic << ")\n"
              << "  ElevHeader:     " << std::dec << sizeof(wnl::proto::ElevHeader) << " bytes (magic 0x"
              << std::hex << wnl::proto::kElevMagic << ")\n"
              << "  KmFrame:        " << std::dec << sizeof(wnl::proto::KmFrame) << " bytes (magic 0x"
              << std::hex << wnl::proto::kKmMagic << ")\n"
              << "  WifiHeader:     " << std::dec << sizeof(wnl::proto::WifiHeader) << " bytes (magic 0x"
              << std::hex << wnl::proto::kWifiMagic << ")\n"
              << "  ProxyHeader:    " << std::dec << sizeof(wnl::proto::ProxyHeader) << " bytes (magic 0x"
              << std::hex << wnl::proto::kProxyMagic << ")\n";
    return 0;
}

int probe_vsock() {
    const bool has_vhost = std::filesystem::exists("/dev/vhost-vsock");
    const bool has_kvm = std::filesystem::exists("/dev/kvm");
    int fd = ::socket(AF_VSOCK, SOCK_STREAM, 0);
    const bool af_vsock_ok = (fd >= 0);
    if (fd >= 0) ::close(fd);
    std::cout << "kvm:         " << (has_kvm ? "present" : "missing") << "\n"
              << "vhost-vsock: " << (has_vhost ? "present" : "missing") << "\n"
              << "AF_VSOCK:    " << (af_vsock_ok ? "supported" : "unsupported") << "\n";
    return 0;
}

int test_unix_bio(const std::string& sock_path) {
    int fd = ::socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return 1;
    sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    if (sock_path.size() >= sizeof(addr.sun_path)) {
        ::close(fd);
        return 2;
    }
    std::strncpy(addr.sun_path, sock_path.c_str(), sizeof(addr.sun_path) - 1);
    if (::connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        ::close(fd);
        return 3;
    }
    wnl::proto::BioHeader hdr{};
    ssize_t n = ::recv(fd, &hdr, sizeof(hdr), MSG_WAITALL);
    ::close(fd);
    if (n != static_cast<ssize_t>(sizeof(hdr))) return 4;
    if (hdr.magic != wnl::proto::kBioMagic) return 5;
    std::cout << "WSFP OK op=" << static_cast<int>(hdr.op)
              << " status=" << static_cast<int>(hdr.status) << "\n";
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    const std::string cmd = argc > 1 ? argv[1] : "selftest";
    if (cmd == "selftest") return print_selftest();
    if (cmd == "probe") return probe_vsock();
    if (cmd == "check-bio-unix" && argc > 2) return test_unix_bio(argv[2]);
    std::cerr << "Usage: " << (argc > 0 ? argv[0] : "wsa-vsock-tool")
              << " [selftest | probe | check-bio-unix <socket>]\n";
    return 1;
}
