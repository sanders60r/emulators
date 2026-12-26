// Test harness: the parts of Common/src/Util.cpp the logger needs, without the registry and YAML.
#include "common/Util.hpp"
#include "common/CommonData.hpp"
#include <j2534/J2534.hpp>
#include <j2534/J2534Channel.hpp>
#include <j2534/J2534_v0404.h>
#include <algorithm>
#include <stdexcept>
namespace common {
std::vector<uint8_t> toVector(uint16_t v) { return { uint8_t(v >> 8), uint8_t(v) }; }
std::vector<uint8_t> toVector(uint32_t v) { return { uint8_t(v >> 24), uint8_t(v >> 16), uint8_t(v >> 8), uint8_t(v) }; }
static PASSTHRU_MSG makePassThruMsg(unsigned long ProtocolID, unsigned long Flags, const std::vector<uint8_t>& data) {
    PASSTHRU_MSG msg{}; msg.ProtocolID = ProtocolID; msg.TxFlags = Flags; msg.DataSize = data.size();
    std::copy(data.begin(), data.end(), msg.Data); return msg;
}
std::unique_ptr<j2534::J2534Channel> openChannel(j2534::J2534& j2534, unsigned long ProtocolID, unsigned long Flags,
                                                 unsigned long Baudrate, bool) {
    auto channel = std::make_unique<j2534::J2534Channel>(j2534, ProtocolID, Flags, Baudrate, Flags);
    std::vector<SCONFIG> config(3);
    config[0].Parameter = DATA_RATE; config[0].Value = channel->getBaudrate();
    config[1].Parameter = LOOPBACK; config[1].Value = 0;
    config[2].Parameter = BIT_SAMPLE_POINT; config[2].Value = 80;
    channel->setConfig(config);
    unsigned long msgId;
    PASSTHRU_MSG f = makePassThruMsg(ProtocolID, Flags, { 0x00, 0x00, 0x00, 0x01 });   // as Antler: odd ids pass
    channel->startMsgFilter(PASS_FILTER, &f, &f, nullptr, msgId);
    f = makePassThruMsg(ProtocolID, Flags, { 0x18, 0xDA, 0x00, 0x00 });
    channel->startMsgFilter(PASS_FILTER, &f, &f, nullptr, msgId);
    return channel;
}
std::unique_ptr<j2534::J2534Channel> openUDSChannel(j2534::J2534&, unsigned long, uint32_t, uint32_t) { throw std::runtime_error("not in test"); }
std::unique_ptr<j2534::J2534Channel> openTP20Channel(j2534::J2534&, unsigned long, uint32_t) { throw std::runtime_error("not in test"); }
std::unique_ptr<j2534::J2534Channel> openLowSpeedChannel(j2534::J2534&, unsigned long) { throw std::runtime_error("not in test"); }
std::unique_ptr<j2534::J2534Channel> openBridgeChannel(j2534::J2534&) { return {}; }
ConfigurationInfo getConfigurationInfoByCarPlatform(CarPlatform) {
    ECUInfo ecm{ 0x7A, 0, "ECM", {}, {}, ProtocolType::CAN };
    BusConfiguration hs{ "HS", ProtocolType::CAN, 500000, 29, { ecm } };
    return ConfigurationInfo{ "P2 test", { hs } };
}
std::tuple<BusConfiguration, ECUInfo> getEcuInfoByEcuId(CarPlatform p, uint32_t) {
    auto c = getConfigurationInfoByCarPlatform(p); return { c.busInfo[0], c.busInfo[0].ecuInfo[0] };
}
}
#include "logger/LogParameters.hpp"
#include <cctype>
namespace common {
uint32_t encodeBigEndian(const std::vector<uint8_t>& d) { uint32_t r{}; auto it = d.cbegin(); for (size_t i = 0; i < 4 && it != d.cend(); ++i, ++it) r += (*it) << (i * 8); return r; }
uint32_t encodeLittleEndian(const std::vector<uint8_t>& d) { uint32_t r{}; auto it = d.crbegin(); for (size_t i = 0; i < 4 && it != d.crend(); ++i, ++it) r += (*it) << (i * 8); return r; }
std::string toLower(std::string s) { for (auto& c : s) c = (char)std::tolower((unsigned char)c); return s; }
void checkUDSError(uint8_t, const uint8_t*, size_t) {}
}
namespace logger {
LogParameters::LogParameters(std::vector<LogParameter> p) : _parameters(std::move(p)) {}
const LogParameters& LogParameters::operator=(const LogParameters& r) { _parameters = r._parameters; return *this; }
const std::vector<LogParameter>& LogParameters::parameters() const { return _parameters; }
}
#include <array>
#include "common/ICanChannel.hpp"
namespace common {
std::vector<uint8_t> readMessageCheckAndGet(common::ICanChannel&, const std::vector<uint8_t>, const std::vector<uint8_t>&, size_t) { throw std::runtime_error("not in test"); }
bool readMessageAndCheck(common::ICanChannel&, const std::vector<uint8_t>, const std::vector<uint8_t>&, size_t) { return false; }
uint32_t encodeBigEndian(uint8_t a, uint8_t b, uint8_t c, uint8_t d) { return a + (b << 8) + (c << 16) + (d << 24); }
}
namespace common { uint32_t generateKeyVolvoFord(const std::array<uint8_t,5>&, const std::array<uint8_t,3>&) { return 0; } }
