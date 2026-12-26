#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>
namespace fs = std::filesystem;
std::string toUtf8(const fs::path& p) { auto u = p.u8string(); return std::string(u.begin(), u.end()); }
#include "patchtool_body.inc"
int main(int argc, char** argv) {
    std::snprintf(fastlogui::g_path, sizeof fastlogui::g_path, "%s", argv[1]);
    fastlogui::apply(std::string(argv[2]) == "add");
    std::cout << (fastlogui::g_ok ? "OK: " : "NO: ") << fastlogui::g_msg << "\n";
}
