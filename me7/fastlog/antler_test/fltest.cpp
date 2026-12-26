// End-to-end test of Antler's logger (Logger.cpp, unchanged sources) against the ME7 emulator's
// virtual J2534 cable: fast log on a patched bin, the normal stream on a stock one.
//   fltest <driver.so> <seconds> <fast 0/1> <channels>
#include "logger/Logger.hpp"
#include "logger/LoggerCallback.hpp"
#include <j2534/J2534.hpp>
#include <common/J2534ChannelProvider.hpp>
#include <common/ICanChannel.hpp>
#include <common/protocols/D2Request.hpp>
#include <common/protocols/D2Message.hpp>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <thread>
#include <vector>
#include <map>
#include <string>

struct Sink : logger::LoggerCallback {
    std::mutex m; std::vector<std::pair<long long, std::vector<double>>> rows; std::atomic<int> started{0};
    void onLogMessage(std::chrono::milliseconds t, const std::vector<double>& v) override {
        std::lock_guard<std::mutex> lk(m); rows.emplace_back(t.count(), v);
    }
    void onStatusChanged(bool s) override { if (s) started = 1; }
};

int main(int argc, char** argv) {
    const char* so = argv[1]; const double secs = atof(argv[2]); const bool fast = atoi(argv[3]) != 0;
    const int nch = argc > 4 ? atoi(argv[4]) : 8;
    // Channels: the test pattern word, nmot-like words from the 50GPHJ PID list, a byte and a long.
    const uint32_t addrs[] = { 0x302DE4, 0x301928, 0x301952, 0x301954, 0x302124, 0x302126, 0x302128, 0x30212A,
                               0x30212C, 0x301940, 0x30212E, 0x302B6C, 0x302736, 0x301924, 0x302B6E, 0x302B70,
                               0x302B72, 0x302B74, 0x302B76, 0x302B88, 0x30A296, 0x303A7E, 0x302C6C, 0x30281A };
    std::vector<logger::LogParameter> ps;
    ps.emplace_back("pattern_w", 0x307300, 2, logger::DataType::Int, 0, "", false, false, 1.0, 0.0, "");
    ps.emplace_back("pattern_b", 0x307302, 1, logger::DataType::Int, 0, "", false, false, 1.0, 0.0, "");
    ps.emplace_back("pattern_l", 0x307304, 4, logger::DataType::Int, 0, "", false, false, 1.0, 0.0, "");
    for (int i = 0; i < nch && i < 24; ++i)
        ps.emplace_back("ch" + std::to_string(i), addrs[i], 2, logger::DataType::Int, 0, "", false, false, 1.0, 0.0, "");
    j2534::J2534 dev(so);
    if (dev.PassThruOpen("ME7 Emulator") != STATUS_NOERROR) { printf("open failed\n"); return 1; }
    {   // the test pattern 12 34 56 78 9A BC at 0x307300, with D2 0xBA (2 bytes a frame)
        common::J2534ChannelProvider prov(dev, common::CarPlatform::P2);
        auto ch = prov.getChannelForEcu(0x7A);
        const uint8_t pat[6] = { 0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC };
        for (int i = 0; i < 6; i += 2) {
            const uint32_t a = 0x307300 + i;
            common::D2Request{ common::D2Message(0x7A, { 0xBA }, { uint8_t(a >> 16), uint8_t(a >> 8), uint8_t(a), pat[i], pat[i + 1] }) }.process(*ch, 1000);
        }
        printf("pattern written\n");
    }
    Sink sink;
    {
        logger::Logger lg(dev, common::CarPlatform::P2, 0x7A, std::string());
        lg.registerCallback(sink);
        lg.setStreaming(true);
        lg.setFastLog(fast);
        lg.start(logger::LogParameters{ ps });
        const auto t0 = std::chrono::steady_clock::now();
        bool sawFast = false;
        while (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() < secs) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            sawFast |= lg.fastLogActive();
        }
        lg.stop();
        printf("fastLogActive seen: %d\n", sawFast);
    }
    std::lock_guard<std::mutex> lk(sink.m);
    const auto& r = sink.rows;
    size_t okPat = 0; long long minGap = 1 << 30, maxGap = 0;
    for (size_t i = 0; i < r.size(); ++i) {
        const auto& v = r[i].second;
        okPat += v[0] == 0x3412 && v[1] == 0x56 && v[2] == 0x78563412u ? 0 : 0; // filled below
        if (i) { long long g = r[i].first - r[i - 1].first; minGap = std::min(minGap, g); maxGap = std::max(maxGap, g); }
    }
    // The pattern bytes in RAM are 12 34 56 78 9A BC: word -> 0x3412 (as a D2 record gives it), byte 0x56, long 78 9A BC xx.
    std::map<std::string, int> seen;
    for (const auto& row : r) {
        char k[96]; snprintf(k, sizeof k, "%.0f/%.0f/%.0f", row.second[0], row.second[1], row.second[2]); seen[k]++;
    }
    const double span = r.size() > 1 ? (r.back().first - r.front().first) / 1000.0 : 0;
    printf("rows %zu over %.2f s = %.1f rows/s, gap ms min %lld max %lld\n", r.size(), span, span > 0 ? (r.size() - 1) / span : 0.0,
           minGap, maxGap);
    for (auto& kv : seen) printf("  pattern %s x%d\n", kv.first.c_str(), kv.second);
    if (!r.empty()) { printf("  last row:"); for (double x : r.back().second) printf(" %.0f", x); printf("\n"); }
    return 0;
}
