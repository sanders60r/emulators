#include "common/ChecksumHelper.hpp"
#include <cstdio>
#include <fstream>
#include <iterator>
int main(int argc, char** argv) {
    std::ifstream in(argv[1], std::ios::binary);
    std::vector<uint8_t> d((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    util::ChecksumHelper h(common::CarPlatform::P2, 0x7A, "");
    printf("supported %d, check before %d\n", h.isSupported(d), h.check(d));
    for (auto& r : util::me7ChecksumRows(d)) if (!r.ok || (r.start <= 0xFE000 && r.end >= 0xFE000) || (r.start <= 0x80EC && r.end >= 0x80EC))
        printf("  row @%zx %06X-%06X ok %d%s\n", r.offset, r.start, r.end, r.ok, (r.start <= 0xFE000 && r.end >= 0xFE000) ? "  <- covers 0xFE000" : (r.start <= 0x80EC && r.end >= 0x80EC) ? "  <- covers 0x80EC" : "");
    int L = util::me7EndChecksumLayout(d); printf("end checksum layout %d ok %d\n", L, L ? util::me7EndChecksumOk(d, L) : -1);
    h.update(d);
    printf("check after update %d\n", h.check(d));
    if (argc > 2) { std::ofstream o(argv[2], std::ios::binary); o.write((const char*)d.data(), d.size()); }
}
