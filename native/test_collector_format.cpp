// Standard-library-only serialization bench. No collector or process APIs.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <locale>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
namespace original {
std::string quote(const std::string& value) {
    std::ostringstream out;
    out << '"';
    for (unsigned char c : value) {
        if (c == '"' || c == '\\') out << '\\' << c;
        else if (c < 32) out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << static_cast<unsigned>(c);
        else out << c;
    }
    out << '"';
    return out.str();
}
std::string hex(uint64_t value) { std::ostringstream s; s << "0x" << std::hex << value; return s.str(); }
std::string bytesHex(const std::vector<unsigned char>& value) {
    std::ostringstream s;
    for (auto byte : value) s << std::hex << std::setw(2) << std::setfill('0') << static_cast<unsigned>(byte);
    return s.str();
}
}
namespace candidate {
#include "collector_format_under_test.inc"
}
struct DigitGroups final : std::numpunct<char> {
    char do_thousands_sep() const override { return '_'; }
    std::string do_grouping() const override { return "\1"; }
};
struct OddNumbers final : std::num_put<char> {
    iter_type do_put(iter_type out, std::ios_base&, char_type, unsigned long value) const override {
        const std::string text = "x" + std::to_string(value) + "x";
        return std::copy(text.begin(), text.end(), out);
    }
};
void require(bool ok) { if (!ok) throw std::runtime_error("format_equivalence_failed"); }
uint64_t checksum(const std::string& s) {
    uint64_t out = 1469598103934665603ull;
    for (unsigned char c : s) { out ^= c; out *= 1099511628211ull; }
    return out;
}
uint64_t checkCases() {
    uint64_t checked=0;
    auto check=[&](const std::string& s) {
        std::vector<unsigned char> b(s.begin(),s.end());
        require(original::quote(s)==candidate::quote(s));
        require(original::bytesHex(b)==candidate::bytesHex(b));++checked;
    };
    check("");std::string all;
    for(unsigned i=0;i<256;++i){std::string s(1,static_cast<char>(i));check(s);all+=s;}
    check(all);check(all+all);check("\"\\\n\r\t");check("plain ASCII");
    for(size_t n : {size_t(15),size_t(16),size_t(17),size_t(255),size_t(256),size_t(4095),size_t(4096)}) {
        std::string s;for(size_t i=0;i<n;++i)s+=static_cast<char>(i%256);check(s);
    }
    std::mt19937 rng(0x72);
    for(unsigned i=0;i<200;++i){std::string s;const auto n=rng()%1025;for(unsigned j=0;j<n;++j)s+=static_cast<char>(rng()%256);check(s);}
    return checked;
}

int main() {
    try {
        const std::locale saved;
        uint64_t checked=0;std::vector<std::string> locales;
        std::locale::global(std::locale::classic());
        require(candidate::bytesHex({0,1,0x7f,0x80,0xff})=="00017f80ff");
        require(candidate::quote(std::string("\0\n",2))=="\"\\u0000\\u000a\"");
        checked+=checkCases();locales.push_back("C");
        std::locale::global(std::locale(std::locale::classic(),new DigitGroups));checked+=checkCases();locales.push_back("custom_group_every_digit");
        std::locale::global(std::locale(std::locale::classic(),new OddNumbers));checked+=checkCases();locales.push_back("custom_num_put");
        for(const char* name : {"en-US","ko-KR",".UTF8"}) {
            std::locale selected;bool available=true;
            try {selected=std::locale(name);}catch(const std::runtime_error&){available=false;}
            if(available){std::locale::global(selected);checked+=checkCases();locales.push_back(name);}
        }
        std::locale::global(std::locale::classic());
        std::cout<<"{\"equivalence_cases\":"<<checked<<",\"locales\":[";
        for(size_t i=0;i<locales.size();++i)std::cout<<(i?",":"")<<original::quote(locales[i]);
        std::cout<<"],\"control_escaping_and_high_bytes_verified\":true}"<<std::endl;
        std::locale::global(saved);return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<std::endl;return 1;}
}
