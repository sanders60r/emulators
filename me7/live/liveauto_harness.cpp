// Test harness for Antler's private/LiveAuto.inc: the live session's automatic KRKTE / TVUB -> FKKVS correction,
// with the KRKTE / TVUB tool's and the FKKVS tool's own fits (InjectorFit.cpp, FkkvsFit.cpp).
// Line protocol on stdin / stdout (live_auto_test.py drives it):
//   init <bin>                       -> JSON: build, KRKTE / TVUB, NOLRA, flex
//   start <baseFirst 0|1> <t>        -> OK
//   s <t> <rpmByte> <te ms> <fk> <lami> <lams> <fr>   -> OK | PASS <n lines> / lines / CELLS 256 raw
//   wait                             -> the waiting text
//   save <out.bin>                   -> what was written
//   state                            -> JSON
// Build: g++ -std=c++20 -I<Antler>/Antler/src -I<Antler>/Antler/private liveauto_harness.cpp
//        <Antler>/Antler/src/InjectorFit.cpp <Antler>/Antler/src/FkkvsFit.cpp -o liveauto_harness
#include <cstdio>
#include <fstream>
#include <iostream>
#include <iterator>
#include <sstream>
#include "InjectorFit.hpp"
#include "FkkvsFit.hpp"
#include "LivePatch.inc"
#include "FlexPatch.inc"
#include "LiveAuto.inc"

int main() {
    std::vector<uint8_t> file;
    livepatch::Profile P;
    krk::Found def;
    liveauto::Engine E;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string cmd;
        in >> cmd;
        if (cmd == "init") {
            std::string p;
            in >> p;
            std::ifstream f(p, std::ios::binary);
            file.assign(std::istreambuf_iterator<char>(f), {});
            P = livepatch::find(file);
            def = krk::findDefs(file, krk::identify(file));
            int nolra = -1;
            bool q = false, flex = false;
            const auto ids = flexpatch::identify(file);
            if (ids.size() == 1) {
                nolra = file[ids[0]->nolra];
                q = ids[0]->q;
                flex = flexpatch::state(file, *ids[0]) == "installed";
            }
            std::printf("{\"ok\":%d,\"build\":\"%s\",\"K\":%d,\"Kraw\":%d,\"Ka\":%u,\"T\":%d,\"Tz\":%u,\"T14\":%.4f,\"nolra\":%d,\"q\":%d,\"flex\":%d,\"cells\":%u}\n",
                        P.ok, P.ok ? P.build->name : "", def.hasK, def.k.raw, def.k.a, def.hasT, def.t.z, def.hasT ? def.t.v[3] : 0.0, nolra, q, flex,
                        P.block + P.cellsOff);
        } else if (cmd == "start") {
            int base = 1;
            double t = 0;
            in >> base >> t;
            liveauto::Axes X;
            for (int i = 0; i < 16; ++i) {
                X.rpm[i] = P.rpmW == 1 ? file[P.block + P.rpmOff + i] : static_cast<uint16_t>(file[P.block + P.rpmOff + 2 * i] | (file[P.block + P.rpmOff + 2 * i + 1] << 8));
                X.te[i] = static_cast<uint16_t>(file[P.block + P.teOff + 2 * i] | (file[P.block + P.teOff + 2 * i + 1] << 8));
            }
            for (int i = 0; i < 256; ++i)
                X.flash[i] = static_cast<uint16_t>(file[P.block + P.cellsOff + 2 * i] | (file[P.block + P.cellsOff + 2 * i + 1] << 8));
            E.start(X, base != 0, t);
            std::printf("OK\n");
        } else if (cmd == "s") {
            liveauto::Sample s;
            in >> s.t >> s.rpmByte >> s.te >> s.fk >> s.lami >> s.lams >> s.fr;
            E.add(s);
            liveauto::Pass p;
            if (E.maybePass(s.t, p)) {
                std::printf("PASS %zu\n", p.lines.size());
                for (const auto& l : p.lines) std::printf("%s\n", l.c_str());
                std::printf("CELLS");
                for (int i = 0; i < 256; ++i) std::printf(" %u", p.cells[i]);
                std::printf("\n");
            } else {
                std::printf("OK\n");
            }
        } else if (cmd == "lag") {
            in >> E.C.lag;
            std::printf("OK\n");
        } else if (cmd == "wait") {
            std::printf("%s\n", E.waiting().c_str());
        } else if (cmd == "state") {
            std::printf("{\"stage\":%d,\"A\":%.6f,\"B\":%.6f,\"passes1\":%d,\"passes2\":%d,\"locked\":%d,\"settled\":%d,\"max2\":%.5f}\n", E.stage, E.A, E.B,
                        E.passes1, E.passes2, E.baseLocked, E.cellsSettled, E.lastMax2);
        } else if (cmd == "s2") {
            for (int i = 0; i < 256; ++i) std::printf("%s%.5f", i ? " " : "", E.s2[i]);
            std::printf("\n");
        } else if (cmd == "save") {
            std::string p, what;
            in >> p;
            const auto out = E.save(file, def, P.block + P.cellsOff, what);
            std::ofstream o(p, std::ios::binary);
            o.write(reinterpret_cast<const char*>(out.data()), static_cast<std::streamsize>(out.size()));
            std::printf("%s\n", what.c_str());
        } else {
            std::printf("?\n");
        }
        std::fflush(stdout);
    }
}
