// Test harness for Antler's private/LiveFlex.inc (the code the live FKKVS screen uses on flex files).
//   liveflex_harness detect <bin>                          -> JSON: what detect() says
//   liveflex_harness ffof <base %> <pct>                    -> fuel factor of pct on a base-% file
//   liveflex_harness zones <bin> <samples.csv> <cell> ...   -> JSON: risk of the cells, zone map
// samples.csv: rpm byte, te raw, sf_learn, rl % (one poll per line, as the live screen polls)
// Build: g++ -std=c++20 -I<Antler>/Antler/private liveflex_harness.cpp -o liveflex_harness
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <sstream>
#include "LivePatch.inc"
#include "LiveFlex.inc"

static std::vector<uint8_t> readFile(const char* p) {
    std::ifstream in(p, std::ios::binary);
    return std::vector<uint8_t>((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

int main(int argc, char** argv) {
    if (argc < 3) return 2;
    const std::string cmd = argv[1];
    if (cmd == "ffof") { std::printf("%.6f\n", flexpatch::ffOf(std::atof(argv[3]), std::atof(argv[2]))); return 0; }
    const auto f = readFile(argv[2]);
    const auto I = liveflex::detect(f);
    if (cmd == "detect") {
        std::printf("{\"flex\":%d,\"version\":\"%s\",\"nLo\":%d,\"nHi\":%d,\"rlLo\":%.3f,\"rlHi\":%.3f,\"tmot\":%.2f,\"base\":%d,\"learn\":%u,\"q\":%d}\n",
                    I.flex, I.version.c_str(), I.nLo, I.nHi, I.rlLo, I.rlHi, I.tmotMin, I.basePct, I.sfLearn, I.B && I.B->q ? 1 : 0);
        return 0;
    }
    if (cmd == "hook") { std::printf("{\"fuel\":%u}\n", I.B ? I.B->hooks[0].at : 0u); return 0; }
    if (cmd != "zones" || argc < 4) return 2;
    // the table's axes, as the live screen reads them from the file
    const auto P = livepatch::find(f);
    if (!P.ok) { std::printf("{\"err\":\"not a live build\"}\n"); return 1; }
    uint16_t rx[16], tx[16];
    for (int i = 0; i < 16; ++i) {
        rx[i] = P.rpmW == 1 ? f[P.block + P.rpmOff + i] : static_cast<uint16_t>(f[P.block + P.rpmOff + 2 * i] | (f[P.block + P.rpmOff + 2 * i + 1] << 8));
        tx[i] = static_cast<uint16_t>(f[P.block + P.teOff + 2 * i] | (f[P.block + P.teOff + 2 * i + 1] << 8));
    }
    liveflex::Zones Z;
    std::ifstream cs(argv[3]);
    std::string line;
    while (std::getline(cs, line)) {
        int rb = 0, te = 0, ln = 0;
        double rl = -1;
        if (std::sscanf(line.c_str(), "%d,%d,%d,%lf", &rb, &te, &ln, &rl) == 4) Z.add(rx, tx, rb, te, ln == 1, rl);
    }
    std::printf("{\"risk\":[");
    for (int a = 4; a < argc; ++a) std::printf("%s%d", a > 4 ? "," : "", liveflex::risk(I, Z, rx, tx, std::atoi(argv[a])));
    int seen = 0, maybe = 0;
    std::string map = "";
    for (int tcol = 0; tcol < 16; ++tcol) {
        map += std::string(tcol ? "," : "") + "\"";
        for (int r = 0; r < 16; ++r) {
            const int k = liveflex::risk(I, Z, rx, tx, r * 16 + tcol);
            map += k == 2 ? 'S' : k == 1 ? 'm' : '.';
        }
        map += "\"";
    }
    for (int c = 0; c < 256; ++c) { const int k = liveflex::risk(I, Z, rx, tx, c); seen += k == 2; maybe += k == 1; }
    std::printf("],\"seen\":%d,\"maybe\":%d,\"k\":%.3f,\"map\":[%s]}\n", seen, maybe, Z.teOverRl(), map.c_str());
    return 0;
}
