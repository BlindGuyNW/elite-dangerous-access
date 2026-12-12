// Fixture mode remains same-image only. Owned-game mode additionally requires
// inherited handles, a protected start handshake and one fixed build/profile.
// No remote write, code patch, injected DLL, privilege escalation or game input.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <tlhelp32.h>
#include <bcrypt.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <cwctype>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#include "ui_lifetime_profile.h"
#pragma comment(lib, "bcrypt.lib")
static_assert(sizeof(void*) == 8, "Windows x64 only");

extern "C" void FixtureAdvanceBoundary(void* holder);
extern "C" unsigned char FixtureReturnSite;
extern "C" void FixtureForeignBreak();
extern "C" unsigned char FixtureForeignBreakpointSite;
extern "C" __declspec(noinline) void FixtureMovieAdvance(void*);
#ifdef ELITE_UI_LIFETIME_FIXTURE
extern "C" void LifetimeFixtureBoundary(const uint64_t* arguments);
extern "C" unsigned char LifetimeFixtureSite;
#endif

namespace {
using Clock = std::chrono::steady_clock;
constexpr DWORD kMeaningfulDr6 = 0xe00f;
constexpr DWORD kTrapFlag = 0x100, kResumeFlag = 0x10000;
constexpr size_t kThreadLimit = 256, kEventLimit = 4096, kLogLimit = 4096;
constexpr uint64_t kMovieMarker = 0x55494556454e5431ULL;
constexpr char kGameHash[] = "ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63";
constexpr uint64_t kGameSite = 0x761915;
bool attachWasAttempted=false;
bool attachmentEstablished=false,drWriteAttempted=false,drWriteSucceeded=false;
bool threadPreflightStarted=false;
std::string outputMode="unknown", outputSession, outputNonce;
const char* outputSource="fixture";
// The preceding call plus the normal-return store and lock-release branch.
constexpr char kGameGate[] = "ff90c0000000c6474e014885db7417834338ff7511488bcb48c74330ffffffff";
const std::string kLimits = "\"product_eligible\":false,\"atomic_frame\":false,\"lifetime_proven\":false,\"game_attach_enabled\":false";

struct Error : std::runtime_error {
    DWORD code;
    explicit Error(const std::string& why, DWORD value = 0) : std::runtime_error(why), code(value) {}
};
void check(bool ok, const char* why) { if (!ok) throw Error(why, GetLastError()); }
struct Handle {
    HANDLE h = nullptr;
    explicit Handle(HANDLE value = nullptr) : h(value) {}
    ~Handle() { if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h); }
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
    operator HANDLE() const { return h; }
};
std::string quote(const std::string& value) {
    std::ostringstream s; s << '"';
    for (unsigned char c : value) {
        if (c == '"' || c == '\\') s << '\\' << c;
        else if (c < 32) s << "\\u" << std::hex << std::setw(4) << std::setfill('0') << static_cast<unsigned>(c);
        else s << c;
    }
    s << '"'; return s.str();
}
std::string utf8(const std::wstring& value) {
    const int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    check(n > 0, "utf8_length"); std::string result(static_cast<size_t>(n), '\0');
    check(WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(), static_cast<int>(value.size()), result.data(), n, nullptr, nullptr) == n, "utf8_conversion");
    return result;
}
std::string hex(uint64_t value) { std::ostringstream s; s << "0x" << std::hex << value; return s.str(); }
std::string bytesHex(const unsigned char* p, size_t n) {
    std::ostringstream s; for (size_t i = 0; i < n; ++i) s << std::hex << std::setw(2) << std::setfill('0') << static_cast<unsigned>(p[i]); return s.str();
}
std::vector<unsigned char> unhex(const std::string& s) {
    if (s.empty() || s.size() % 2) throw Error("invalid_hex");
    std::vector<unsigned char> out;
    for (size_t i = 0; i < s.size(); i += 2) {
        auto digit = [](char c) -> unsigned { if (c >= '0' && c <= '9') return c-'0'; if (c >= 'a' && c <= 'f') return c-'a'+10; throw Error("hex_must_be_lowercase"); };
        out.push_back(static_cast<unsigned char>(digit(s[i])*16+digit(s[i+1])));
    }
    return out;
}
uint64_t number(const std::wstring& s) {
    if (s.empty() || s.front() == L'+' || s.front() == L'-' || iswspace(s.front())) throw Error("invalid_integer");
    size_t n = 0;
    try { auto value = std::stoull(s, &n, s.size()>2 && s[0]==L'0' && s[1]==L'x' ? 16 : 10); if (n != s.size()) throw Error("invalid_integer"); return value; }
    catch (...) { throw Error("invalid_integer"); }
}
uint64_t created(HANDLE process) {
    FILETIME c{}, e{}, k{}, u{}; check(GetProcessTimes(process, &c, &e, &k, &u) != 0, "process_creation_unavailable");
    return static_cast<uint64_t>(c.dwHighDateTime)<<32 | c.dwLowDateTime;
}
uint64_t threadCreated(HANDLE thread) {
    FILETIME c{}, e{}, k{}, u{}; check(GetThreadTimes(thread, &c, &e, &k, &u) != 0, "thread_creation_unavailable");
    return static_cast<uint64_t>(c.dwHighDateTime)<<32 | c.dwLowDateTime;
}
std::wstring ownPath() {
    std::wstring p(32768, L'\0'); DWORD n = GetModuleFileNameW(nullptr, p.data(), static_cast<DWORD>(p.size()));
    check(n && n < p.size(), "own_path_unavailable"); p.resize(n); return p;
}
std::wstring canonical(HANDLE f) {
    std::wstring p(32768, L'\0'); DWORD n = GetFinalPathNameByHandleW(f, p.data(), static_cast<DWORD>(p.size()), FILE_NAME_NORMALIZED);
    check(n && n < p.size(), "canonical_path_unavailable"); p.resize(n);
    std::transform(p.begin(), p.end(), p.begin(), [](wchar_t c) { return static_cast<wchar_t>(towlower(c)); }); return p;
}
std::wstring canonicalInput(const std::wstring& p) {
    if (p.size() < 3 || p[1] != L':' || (p[2] != L'\\' && p[2] != L'/') || p.find(L"..") != std::wstring::npos) throw Error("path_must_be_absolute_canonical_drive_path");
    std::wstring full(32768, L'\0'); DWORD n = GetFullPathNameW(p.c_str(), static_cast<DWORD>(full.size()), full.data(), nullptr);
    check(n && n < full.size(), "full_path_failed"); full.resize(n);
    std::wstring given = p; std::replace(given.begin(), given.end(), L'/', L'\\');
    if (_wcsicmp(given.c_str(), full.c_str()) != 0) throw Error("noncanonical_path");
    std::transform(full.begin(), full.end(), full.begin(), [](wchar_t c) { return static_cast<wchar_t>(towlower(c)); });
    return L"\\\\?\\" + full;
}
BY_HANDLE_FILE_INFORMATION info(HANDLE f) { BY_HANDLE_FILE_INFORMATION i{}; check(GetFileInformationByHandle(f, &i) != 0, "file_identity_failed"); return i; }
bool sameFile(const BY_HANDLE_FILE_INFORMATION& a, const BY_HANDLE_FILE_INFORMATION& b) {
    return a.dwVolumeSerialNumber==b.dwVolumeSerialNumber && a.nFileIndexHigh==b.nFileIndexHigh && a.nFileIndexLow==b.nFileIndexLow && a.nFileSizeHigh==b.nFileSizeHigh && a.nFileSizeLow==b.nFileSizeLow && CompareFileTime(&a.ftLastWriteTime,&b.ftLastWriteTime)==0;
}
std::string sha256(HANDLE f) {
    BCRYPT_ALG_HANDLE alg=nullptr; BCRYPT_HASH_HANDLE hash=nullptr;
    std::array<unsigned char, 32> digest{}; std::vector<unsigned char> buf(1024*1024);
    auto clean=[&]() { if(hash) BCryptDestroyHash(hash); if(alg) BCryptCloseAlgorithmProvider(alg,0); };
    try {
        if (BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,0)<0 || BCryptCreateHash(alg,&hash,nullptr,0,nullptr,0,0)<0) throw Error("sha256_init");
        LARGE_INTEGER zero{}; check(SetFilePointerEx(f,zero,nullptr,FILE_BEGIN)!=0,"hash_seek");
        for (;;) { DWORD n=0; check(ReadFile(f,buf.data(),static_cast<DWORD>(buf.size()),&n,nullptr)!=0,"hash_read"); if(!n) break; if(BCryptHashData(hash,buf.data(),n,0)<0) throw Error("hash_update"); }
        if(BCryptFinishHash(hash,digest.data(),static_cast<ULONG>(digest.size()),0)<0) throw Error("hash_finish");
    } catch (...) { clean(); throw; }
    clean(); return bytesHex(digest.data(),digest.size());
}
std::vector<unsigned char> fileRead(HANDLE f, uint64_t offset, size_t n) {
    LARGE_INTEGER p{}; p.QuadPart=static_cast<LONGLONG>(offset); check(SetFilePointerEx(f,p,nullptr,FILE_BEGIN)!=0,"file_seek");
    std::vector<unsigned char> out(n); DWORD got=0; check(ReadFile(f,out.data(),static_cast<DWORD>(n),&got,nullptr)!=0 && got==n,"file_partial_read"); return out;
}
std::vector<unsigned char> fileCode(HANDLE f, uint64_t rva, size_t size) {
    auto b=fileRead(f,0,sizeof(IMAGE_DOS_HEADER)); IMAGE_DOS_HEADER dos{}; memcpy(&dos,b.data(),sizeof(dos));
    if(dos.e_magic!=IMAGE_DOS_SIGNATURE || dos.e_lfanew<0 || dos.e_lfanew>0x100000) throw Error("bad_dos_header");
    b=fileRead(f,static_cast<uint64_t>(dos.e_lfanew),sizeof(IMAGE_NT_HEADERS64)); IMAGE_NT_HEADERS64 nt{}; memcpy(&nt,b.data(),sizeof(nt));
    if(nt.Signature!=IMAGE_NT_SIGNATURE || nt.FileHeader.Machine!=IMAGE_FILE_MACHINE_AMD64 || nt.OptionalHeader.Magic!=IMAGE_NT_OPTIONAL_HDR64_MAGIC || nt.FileHeader.NumberOfSections>96) throw Error("not_amd64_pe");
    b=fileRead(f,static_cast<uint64_t>(dos.e_lfanew)+24+nt.FileHeader.SizeOfOptionalHeader,static_cast<size_t>(nt.FileHeader.NumberOfSections)*sizeof(IMAGE_SECTION_HEADER));
    for(size_t i=0;i<nt.FileHeader.NumberOfSections;++i) {
        IMAGE_SECTION_HEADER s{}; memcpy(&s,b.data()+i*sizeof(s),sizeof(s));
        if(rva>=s.VirtualAddress && rva-s.VirtualAddress<=s.SizeOfRawData && size<=s.SizeOfRawData-(rva-s.VirtualAddress)) {
            if(!(s.Characteristics&IMAGE_SCN_MEM_EXECUTE) || (s.Characteristics&IMAGE_SCN_MEM_WRITE)) throw Error("target_section_not_readonly_executable");
            return fileRead(f,s.PointerToRawData+rva-s.VirtualAddress,size);
        }
    }
    throw Error("target_rva_outside_file_code");
}
std::vector<unsigned char> remote(HANDLE p, uint64_t address, size_t n) {
    if(!address || !n || n>4096 || address>=0x800000000000ULL || n>0x800000000000ULL-address) throw Error("invalid_bounded_read");
    uint64_t cursor=address;
    while(cursor<address+n) {
        MEMORY_BASIC_INFORMATION m{}; check(VirtualQueryEx(p,reinterpret_cast<void*>(cursor),&m,sizeof(m))==sizeof(m),"query_read_mapping");
        const DWORD prot=m.Protect&0xff;
        if(m.State!=MEM_COMMIT || (m.Protect&PAGE_GUARD) || !(prot==PAGE_READONLY||prot==PAGE_READWRITE||prot==PAGE_WRITECOPY||prot==PAGE_EXECUTE_READ||prot==PAGE_EXECUTE_READWRITE||prot==PAGE_EXECUTE_WRITECOPY)) throw Error("unreadable_mapping");
        uint64_t end=reinterpret_cast<uint64_t>(m.BaseAddress)+m.RegionSize;
        if(end<=cursor) throw Error("mapping_overflow"); cursor=std::min(end,address+n);
    }
    std::vector<unsigned char> out(n); SIZE_T got=0;
    check(ReadProcessMemory(p,reinterpret_cast<void*>(address),out.data(),n,&got)!=0 && got==n,"read_partial_or_failed"); return out;
}
template<class T> T value(HANDLE p,uint64_t address) { auto b=remote(p,address,sizeof(T)); T out{}; memcpy(&out,b.data(),sizeof(T)); return out; }
std::string drJson(const CONTEXT& c) { return "{\"dr0\":"+quote(hex(c.Dr0))+",\"dr1\":"+quote(hex(c.Dr1))+",\"dr2\":"+quote(hex(c.Dr2))+",\"dr3\":"+quote(hex(c.Dr3))+",\"dr6\":"+quote(hex(c.Dr6))+",\"dr7\":"+quote(hex(c.Dr7))+"}"; }
bool sameDr(const CONTEXT& a,const CONTEXT& b) { return a.Dr0==b.Dr0 && a.Dr1==b.Dr1 && a.Dr2==b.Dr2 && a.Dr3==b.Dr3 && a.Dr6==b.Dr6 && a.Dr7==b.Dr7; }
bool sameArmedDr(CONTEXT a,CONTEXT b) {
    // Intel DR7 bit 10 is reserved/read-as-one in hardware. Windows may expose
    // 0 immediately after SetThreadContext and 1 after the thread executes.
    a.Dr7&=~0x400ULL; b.Dr7&=~0x400ULL; return sameDr(a,b);
}
CONTEXT context(HANDLE h) { CONTEXT c{}; c.ContextFlags=CONTEXT_DEBUG_REGISTERS|CONTEXT_CONTROL|CONTEXT_INTEGER; check(GetThreadContext(h,&c)!=0,"get_thread_context"); return c; }
bool conflicted(const CONTEXT& c) { return c.Dr0||c.Dr1||c.Dr2||c.Dr3||(c.Dr7&0xffff23ffULL)||(c.Dr6&kMeaningfulDr6)||(c.EFlags&kTrapFlag); }
uint64_t moduleBase(HANDLE snapshot,const std::wstring& name) {
    MODULEENTRY32W m{}; m.dwSize=sizeof(m); check(Module32FirstW(snapshot,&m)!=0,"module_first");
    do { if(_wcsicmp(m.szModule,name.c_str())==0) return reinterpret_cast<uint64_t>(m.modBaseAddr); } while(Module32NextW(snapshot,&m));
    throw Error("required_module_missing");
}
std::string stamp() { SYSTEMTIME t{}; GetSystemTime(&t); char s[40]{}; sprintf_s(s,"%04u-%02u-%02uT%02u:%02u:%02u.%03uZ",t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond,t.wMilliseconds); return s; }
void emit(const std::string& kind,const std::string& payload,const std::string& when=stamp(),const char* source="fixture") { std::cout<<"{\"schema\":1,\"source\":"<<quote(source)<<",\"kind\":"<<quote(kind)<<",\"observed_at\":"<<quote(when)<<",\"payload\":{"<<payload<<"}}"<<std::endl; }
std::string runContext() { return "\"mode\":"+quote(outputMode)+",\"session_id\":"+quote(outputSession)+",\"nonce\":"+quote(outputNonce); }
std::string runIdentity() {
    return runContext()+",\"attach_attempted\":"+std::string(attachWasAttempted?"true":"false");
}
std::string rejectionState() {
    return ",\"attached_once\":"+std::string(attachmentEstablished?"true":"false")+
        ",\"dr_modification_attempted\":"+std::string(drWriteAttempted?"true":"false")+
        ",\"dr_modified_once\":"+std::string(drWriteSucceeded?"true":"false")+
        ",\"thread_preflight_attempted\":"+std::string(threadPreflightStarted?"true":"false")+
        ",\"no_attach_verified\":"+std::string(!attachWasAttempted&&!attachmentEstablished&&!drWriteAttempted?"true":"false")+
        ",\"cleanup_verified\":"+std::string(!threadPreflightStarted&&!attachWasAttempted&&!drWriteAttempted?"true":"false")+
        ",\"detached\":false,\"restoration_verified\":false,\"observation_success\":false";
}
struct Log {
    std::vector<std::array<std::string,3>> rows;
    void add(const std::string& kind,const std::string& p) { if(rows.size()>=kLogLimit) throw Error("record_limit"); rows.push_back({kind,p,stamp()}); }
    void flush() const { for(const auto& r:rows) emit(r[0],r[1]+","+(r[0]=="ui_probe_finished"?runIdentity():runContext()),r[2],outputSource); }
};

// Fixed anchors exist only in this exact fixture image. The probe reads their
// image-relative location, rather than accepting arbitrary owner-read plans.
struct Anchors { std::array<unsigned char,32> nonce{}; uint64_t holder=0,movie=0; } fixtureAnchors;
alignas(16) std::array<unsigned char,0xb0> fixtureHolder{}, otherHolder{};
struct Movie { uint64_t marker=kMovieMarker; std::atomic<uint64_t> calls{0}; } fixtureMovie;
std::atomic<bool> fixtureStop{false}, wrongOwner{false};
std::atomic<bool> fixtureHotRun{false};
std::atomic<DWORD> raiseCode{0};
std::atomic<unsigned> handledExceptions{0};
std::atomic<unsigned> ownedSiteExceptions{0},zeroDrOwnedSiteExceptions{0};
std::atomic<DWORD> lastEscapedTid{0};
std::atomic<uint64_t> lastEscapedDr0{0},lastEscapedDr6{0},lastEscapedDr7{0};
// An opt-in incompatibility experiment on the fixture's own worker only. This
// setting is never queried, changed, or cleared by either observer mode.
std::atomic<bool> fixtureHideRequest{false};
std::atomic<LONG> fixtureHideStatus{static_cast<LONG>(0xc0000002UL)};
HANDLE fixtureHideDone=nullptr;
HANDLE fixtureRun=nullptr;
HANDLE fixtureBurstRun=nullptr;
alignas(16) std::array<std::array<unsigned char,0xb0>,16> fixtureBurstHolders{};
LONG CALLBACK exceptionHandler(PEXCEPTION_POINTERS e) {
    const DWORD code=e->ExceptionRecord->ExceptionCode;
    if(code==0xe0424242 || code==EXCEPTION_BREAKPOINT || code==EXCEPTION_SINGLE_STEP) {
        if(code==EXCEPTION_BREAKPOINT) {
            if(e->ExceptionRecord->ExceptionAddress!=&FixtureForeignBreakpointSite) return EXCEPTION_CONTINUE_SEARCH;
            e->ContextRecord->Rip=reinterpret_cast<uint64_t>(&FixtureForeignBreakpointSite)+1;
        }
        ++handledExceptions;
        // Fixture-only containment: a leaked execute breakpoint after abrupt
        // debugger death must be observable without an infinite fault loop.
        bool fixtureSite=e->ContextRecord->Rip==reinterpret_cast<uint64_t>(&FixtureReturnSite);
#ifdef ELITE_UI_LIFETIME_FIXTURE
        fixtureSite=fixtureSite||e->ContextRecord->Rip==reinterpret_cast<uint64_t>(&LifetimeFixtureSite);
#endif
        if(code==EXCEPTION_SINGLE_STEP && fixtureSite) {
            ++ownedSiteExceptions;
            const auto& c=*e->ContextRecord;
            if(!(c.Dr0|c.Dr1|c.Dr2|c.Dr3|c.Dr6|c.Dr7)) ++zeroDrOwnedSiteExceptions;
            lastEscapedTid=GetCurrentThreadId();lastEscapedDr0=c.Dr0;lastEscapedDr6=c.Dr6;lastEscapedDr7=c.Dr7;
            e->ContextRecord->EFlags|=kResumeFlag;
        }
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    return EXCEPTION_CONTINUE_SEARCH;
}
DWORD WINAPI fixtureWorker(void* argument) {
    bool immediate=argument!=nullptr;
    while(!fixtureStop.load()) {
        if(!immediate && WaitForSingleObject(fixtureRun,30)!=WAIT_OBJECT_0) continue;
        immediate=false;
        if(fixtureHideRequest.exchange(false)) {
            using SetThreadInformation=LONG (NTAPI*)(HANDLE,ULONG,PVOID,ULONG);
            auto function=reinterpret_cast<SetThreadInformation>(GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"NtSetInformationThread"));
            // THREADINFOCLASS 17 is recorded by phnt, not a public Win32
            // delivery guarantee. Missing/refused calls remain explicit.
            fixtureHideStatus=function?function(GetCurrentThread(),17,nullptr,0):static_cast<LONG>(0xc0000002UL);
            check(SetEvent(fixtureHideDone)!=0,"fixture_hide_ack");
            continue;
        }
        const DWORD code=raiseCode.exchange(0);
        if(code==EXCEPTION_BREAKPOINT) FixtureForeignBreak();
        else if(code) RaiseException(code,0,0,nullptr);
        const bool hot=fixtureHotRun.exchange(false);
        const auto hotDeadline=Clock::now()+std::chrono::milliseconds(1000);
        for(unsigned i=0;!fixtureStop.load() && (hot?Clock::now()<hotDeadline:i<128);++i) {
            auto* holder=wrongOwner.load()?otherHolder.data():fixtureHolder.data();
            auto* lock=reinterpret_cast<CRITICAL_SECTION*>(holder+0x70); EnterCriticalSection(lock);
            *reinterpret_cast<uint64_t*>(holder+0xa0)=GetCurrentThreadId();
            *reinterpret_cast<uint32_t*>(holder+0xa8)=1;
            FixtureAdvanceBoundary(holder);
            *reinterpret_cast<uint32_t*>(holder+0xa8)=0;
            LeaveCriticalSection(lock); if(!hot) Sleep(20);
        }
    }
    return 0;
}
DWORD WINAPI fixtureBurstWorker(void* argument) {
    auto* holder=static_cast<unsigned char*>(argument);
    WaitForSingleObject(fixtureBurstRun,INFINITE);
    while(!fixtureStop.load()) {
        auto* lock=reinterpret_cast<CRITICAL_SECTION*>(holder+0x70); EnterCriticalSection(lock);
        *reinterpret_cast<uint64_t*>(holder+0xa0)=GetCurrentThreadId();
        *reinterpret_cast<uint32_t*>(holder+0xa8)=1;
        FixtureAdvanceBoundary(holder);
        *reinterpret_cast<uint32_t*>(holder+0xa8)=0;
        LeaveCriticalSection(lock); Sleep(2);
    }
    return 0;
}
int fixture() {
    if(BCryptGenRandom(nullptr,fixtureAnchors.nonce.data(),static_cast<ULONG>(fixtureAnchors.nonce.size()),BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0) throw Error("fixture_nonce_failed");
    fixtureAnchors.holder=reinterpret_cast<uint64_t>(fixtureHolder.data()); fixtureAnchors.movie=reinterpret_cast<uint64_t>(&fixtureMovie);
    for(auto* h:{fixtureHolder.data(),otherHolder.data()}) { *reinterpret_cast<uint64_t*>(h+0x18)=fixtureAnchors.movie; InitializeCriticalSection(reinterpret_cast<CRITICAL_SECTION*>(h+0x70)); }
    Handle run(CreateEventW(nullptr,FALSE,FALSE,nullptr)); check(run.h!=nullptr,"fixture_event"); fixtureRun=run;
    Handle burst(CreateEventW(nullptr,TRUE,FALSE,nullptr)); check(burst.h!=nullptr,"fixture_burst_event"); fixtureBurstRun=burst;
    Handle hideDone(CreateEventW(nullptr,TRUE,FALSE,nullptr)); check(hideDone.h!=nullptr,"fixture_hide_event"); fixtureHideDone=hideDone;
    AddVectoredExceptionHandler(1,exceptionHandler);
    std::vector<std::unique_ptr<Handle>> threads;
    auto spawn=[&](bool immediate=false) { DWORD tid=0; HANDLE h=CreateThread(nullptr,0,fixtureWorker,immediate?reinterpret_cast<void*>(1):nullptr,0,&tid); check(h!=nullptr,"fixture_thread"); threads.push_back(std::make_unique<Handle>(h)); return tid; };
    const DWORD tid=spawn(); const uint64_t base=reinterpret_cast<uint64_t>(GetModuleHandleW(nullptr)), site=reinterpret_cast<uint64_t>(&FixtureReturnSite);
    bool heldWorker=false,burstPrepared=false;
    emit("fixture_ready","\"pid\":"+std::to_string(GetCurrentProcessId())+",\"creation_filetime\":"+quote(std::to_string(created(GetCurrentProcess())))+",\"path\":"+quote(utf8(ownPath()))+",\"nonce\":"+quote(bytesHex(fixtureAnchors.nonce.data(),32))+",\"holder\":"+quote(hex(fixtureAnchors.holder))+",\"movie\":"+quote(hex(fixtureAnchors.movie))+",\"target_rva\":"+quote(hex(site-base))+",\"code_hex\":"+quote(bytesHex(&FixtureReturnSite,11))+",\"worker_tid\":"+std::to_string(tid)+
        ",\"fixture_diagnostic_addresses\":{\"escaped\":"+quote(hex(reinterpret_cast<uint64_t>(&ownedSiteExceptions)))+
        ",\"zero_dr_escaped\":"+quote(hex(reinterpret_cast<uint64_t>(&zeroDrOwnedSiteExceptions)))+
        ",\"last_tid\":"+quote(hex(reinterpret_cast<uint64_t>(&lastEscapedTid)))+
        ",\"last_dr0\":"+quote(hex(reinterpret_cast<uint64_t>(&lastEscapedDr0)))+
        ",\"last_dr6\":"+quote(hex(reinterpret_cast<uint64_t>(&lastEscapedDr6)))+
        ",\"last_dr7\":"+quote(hex(reinterpret_cast<uint64_t>(&lastEscapedDr7)))+"}");
    std::string line;
    while(std::getline(std::cin,line)) {
        if(line=="quit") break;
        if(line=="hide-worker") {
            BOOL debugger=TRUE;check(CheckRemoteDebuggerPresent(GetCurrentProcess(),&debugger)!=0,"fixture_hide_debug_check");
            if(debugger || fixtureMovie.calls.load()!=0) throw Error("fixture_hide_requires_before_attach_and_run");
            ResetEvent(hideDone);fixtureHideRequest=true;check(SetEvent(fixtureRun)!=0,"fixture_hide_signal");
            check(WaitForSingleObject(hideDone,2000)==WAIT_OBJECT_0,"fixture_hide_timeout");
            emit("fixture_command","\"command\":\"hide-worker\",\"thread_id\":"+std::to_string(tid)+",\"native_status\":"+quote(hex(static_cast<ULONG>(fixtureHideStatus.load())))+",\"self_thread_only\":true,\"game_connected\":false");
        } else if(line=="prepare-burst") {
            if(burstPrepared) throw Error("fixture_burst_already_prepared"); burstPrepared=true;
            for(auto& h:fixtureBurstHolders) {
                *reinterpret_cast<uint64_t*>(h.data()+0x18)=fixtureAnchors.movie;
                InitializeCriticalSection(reinterpret_cast<CRITICAL_SECTION*>(h.data()+0x70));
                DWORD burstTid=0; HANDLE th=CreateThread(nullptr,0,fixtureBurstWorker,h.data(),0,&burstTid);
                check(th!=nullptr,"fixture_burst_thread"); threads.push_back(std::make_unique<Handle>(th));
            }
            emit("fixture_command","\"command\":\"prepare-burst\",\"workers\":16");
        } else if(line=="run-burst") {
            if(!burstPrepared) throw Error("fixture_burst_not_prepared"); check(SetEvent(burst)!=0,"fixture_burst_signal");
            emit("fixture_command","\"command\":\"run-burst\",\"workers\":16");
        } else if(line=="run" || line=="run-hot" || line=="run-new" || line=="wrong-owner" || line=="exception" || line=="foreign-break" || line=="foreign-single" || line=="fatal") {
            DWORD newTid=0; if(line=="run-new") newTid=spawn(true);
            wrongOwner.store(line=="wrong-owner");
            fixtureHotRun.store(line=="run-hot");
            if(line=="exception") raiseCode.store(0xe0424242);
            if(line=="foreign-break") raiseCode.store(EXCEPTION_BREAKPOINT);
            if(line=="foreign-single") raiseCode.store(EXCEPTION_SINGLE_STEP);
            if(line=="fatal") raiseCode.store(0xe0424243);
            if(line!="run-new") check(SetEvent(fixtureRun)!=0,"fixture_run_signal"); emit("fixture_command","\"command\":"+quote(line)+",\"new_tid\":"+std::to_string(newTid));
        } else if(line=="conflict" || line=="hold-thread") {
            HANDLE h=*threads.front(); DWORD old=SuspendThread(h); check(old!=static_cast<DWORD>(-1),"fixture_suspend");
            CONTEXT c=context(h); BOOL ok=TRUE;
            if(line=="conflict") { c.ContextFlags=CONTEXT_DEBUG_REGISTERS; c.Dr2=reinterpret_cast<uint64_t>(&FixtureMovieAdvance); c.Dr7|=0x10; ok=SetThreadContext(h,&c); }
            c=context(h);
            // Preserve somebody else's pre-existing suspend count in the probe.
            DWORD resumed=0;
            // Keep the collision present until the observer's pre-attach check.
            // A runnable thread can have its user debug state normalized by OS
            // context transitions; the test must prove the state it asserts.
            if(line=="hold-thread" || line=="conflict") heldWorker=true; else resumed=ResumeThread(h);
            check(ok!=0 && resumed!=static_cast<DWORD>(-1),"fixture_conflict_setup");
            emit("fixture_conflict","\"thread_id\":"+std::to_string(GetThreadId(h))+",\"registers\":"+drJson(c));
        } else if(line=="snapshot") {
            std::ostringstream rows; rows<<'['; bool first=true;
            for(const auto& h:threads) {
                if(WaitForSingleObject(*h,0)==WAIT_OBJECT_0) continue;
                DWORD old=SuspendThread(*h); check(old!=static_cast<DWORD>(-1),"fixture_snapshot_suspend");
                CONTEXT c=context(*h); DWORD resumed=ResumeThread(*h); check(resumed!=static_cast<DWORD>(-1),"fixture_snapshot_resume");
                if(!first) rows<<','; first=false;
                rows<<"{\"thread_id\":"<<GetThreadId(*h)<<",\"registers\":"<<drJson(c)<<",\"suspend_count_before\":"<<old<<",\"eflags\":"<<quote(hex(c.EFlags))<<'}';
            }
            rows<<']'; BOOL debugged=FALSE; check(CheckRemoteDebuggerPresent(GetCurrentProcess(),&debugged)!=0,"fixture_debug_check");
            emit("fixture_snapshot","\"debugger_present\":"+std::string(debugged?"true":"false")+",\"calls\":"+std::to_string(fixtureMovie.calls.load())+",\"handled_exceptions\":"+std::to_string(handledExceptions.load())+
                ",\"own_site_exceptions\":"+std::to_string(ownedSiteExceptions.load())+",\"zero_dr_own_site_exceptions\":"+std::to_string(zeroDrOwnedSiteExceptions.load())+
                ",\"last_escaped_tid\":"+std::to_string(lastEscapedTid.load())+",\"last_escaped_dr0\":"+quote(hex(lastEscapedDr0.load()))+
                ",\"last_escaped_dr6\":"+quote(hex(lastEscapedDr6.load()))+",\"last_escaped_dr7\":"+quote(hex(lastEscapedDr7.load()))+",\"threads\":"+rows.str());
        } else if(line=="exit") { emit("fixture_exiting","\"exit_code\":0"); ExitProcess(0); }
        else throw Error("unknown_fixture_command");
    }
    fixtureStop.store(true); SetEvent(fixtureRun);SetEvent(fixtureBurstRun);
    if(heldWorker) check(ResumeThread(*threads.front())!=static_cast<DWORD>(-1),"fixture_owned_suspend_release");
    for(const auto& h:threads) check(WaitForSingleObject(*h,5000)==WAIT_OBJECT_0,"fixture_join");
    for(auto* h:{fixtureHolder.data(),otherHolder.data()}) DeleteCriticalSection(reinterpret_cast<CRITICAL_SECTION*>(h+0x70));
    if(burstPrepared) for(auto& h:fixtureBurstHolders) DeleteCriticalSection(reinterpret_cast<CRITICAL_SECTION*>(h.data()+0x70));
    return 0;
}

#ifdef ELITE_UI_LIFETIME_FIXTURE
// Only a target started with --fixture-lifetime creates this invented address
// space. It is never an alternative main image for --probe-owned-game.
struct LifetimeFixtureAnchors {
    std::array<unsigned char,32> nonce{};
    uint64_t arena=0,profile=0;
} lifetimeFixtureAnchors;
std::array<uint64_t,3> lifetimeFixtureRegisters{}; // E, H, Button G
std::atomic<uint64_t> lifetimeFixtureCalls{0};
DWORD WINAPI lifetimeWorker(void* argument) {
    if(argument) WaitForSingleObject(fixtureBurstRun,INFINITE);
    else WaitForSingleObject(fixtureRun,INFINITE);
    for(unsigned i=0;i<256&&!fixtureStop.load();++i) {
        const DWORD code=raiseCode.exchange(0);
        if(code==EXCEPTION_BREAKPOINT) FixtureForeignBreak();
        else if(code) RaiseException(code,0,0,nullptr);
        LifetimeFixtureBoundary(lifetimeFixtureRegisters.data());++lifetimeFixtureCalls;Sleep(2);
    }
    return 0;
}
int lifetimeFixture(const std::string& name) {
    using namespace elite_ui_lifetime;
    const auto id=profile_id(name);
    if(BCryptGenRandom(nullptr,lifetimeFixtureAnchors.nonce.data(),32,BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0) throw Error("lifetime_fixture_nonce_failed");
    auto* arena=static_cast<unsigned char*>(VirtualAlloc(nullptr,static_cast<SIZE_T>(kImageSize),MEM_RESERVE,PAGE_NOACCESS));check(arena!=nullptr,"lifetime_fixture_arena");
    auto* heap=static_cast<unsigned char*>(VirtualAlloc(nullptr,0x20000,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE));check(heap!=nullptr,"lifetime_fixture_heap");
    const auto b=reinterpret_cast<uint64_t>(arena),h=reinterpret_cast<uint64_t>(heap);
    lifetimeFixtureAnchors.arena=b;lifetimeFixtureAnchors.profile=static_cast<uint64_t>(id);
    auto bytes=[&](uint64_t address,const void* data,size_t length) {
        if(address>=b&&address+length<=b+kImageSize) {
            const auto page=address&~0xfffULL,end=(address+length+0xfff)&~0xfffULL;
            check(VirtualAlloc(reinterpret_cast<void*>(page),static_cast<SIZE_T>(end-page),MEM_COMMIT,PAGE_READWRITE)!=nullptr,"lifetime_fixture_page");
        } else if(address<h||address+length>h+0x20000) throw Error("lifetime_fixture_write_bounds");
        memcpy(reinterpret_cast<void*>(address),data,length);
    };
    auto put=[&](uint64_t address,uint64_t n) { bytes(address,&n,8); };
    auto dword=[&](uint64_t address,uint32_t n) { bytes(address,&n,4); };
    const uint64_t groups=h+0x1000,c=h+0x2000,u=h+0x3000,e=h+0x4000,holder=h+0x5000,movie=h+0x6000;
    const uint64_t meta=h+0x7000,node=h+0x8000,pairs=h+0x9000,record=h+0xa000,dispatch=h+0xb000,g=u+0x5b0;
    const auto gate=gate_bytes(id);bytes(b+profile(id).gate_rva,gate.data(),gate.size());
    put(b+kDescriptor-8,b+kDescriptorVtable);put(b+kDescriptorVtable,b+kCallback);
    put(b+kRegistry+0x30,1);put(b+kRegistry+0x38,groups);put(b+kRegistry+0x60,0);
    dword(groups,7);put(groups+0x18,1);put(groups+0x20,pairs);put(pairs,b+kDescriptor);put(pairs+8,record);
    dword(record+4,7);put(record+8,b+kDescriptor);put(record+0x10,b+kRegistry+0x68);
    put(record+0x30,1);put(record+0x38,1);put(record+0x40,dispatch);put(dispatch,c+0x80);put(c+0x80,(7ULL<<32)|2);
    put(c,b+0x5607b38);put(c+8,b+0x5607b68);put(c+0x58,b+0x5607c68);put(c+0x150,u);
    put(u,b+kManagerVtable);put(u+0x760,c);put(u+0x790,c+0x58);
    put(e,b+kResourceVtable);put(e+0x100,u);put(e+0x108,meta);put(e+0xe0,8);put(e+0x3a8,holder);dword(e+0x478,1);
    put(holder,b+kHolderVtable);put(holder+0x18,movie);put(movie,b+kMovieVtable);dword(meta+0x14,0xfff1);dword(meta+0x18,0x3fa00000);
    put(g,b+kButtonVtable);put(g+8,1);put(g+0x10,2);put(g+0x18,4);put(g+0x20,8);put(g+0x28,node);put(g+0x30,node);dword(g+0x3c,1);
    put(node,g+0x28);put(node+8,g+0x28);put(node+16,e);lifetimeFixtureRegisters={e,holder,g};
    Handle run(CreateEventW(nullptr,FALSE,FALSE,nullptr)),burst(CreateEventW(nullptr,TRUE,FALSE,nullptr));check(run.h&&burst.h,"lifetime_fixture_events");fixtureRun=run;fixtureBurstRun=burst;
    AddVectoredExceptionHandler(1,exceptionHandler);
    std::vector<std::unique_ptr<Handle>> workers;
    auto spawn=[&](bool isBurst=false) { DWORD tid=0;HANDLE th=CreateThread(nullptr,0,lifetimeWorker,isBurst?reinterpret_cast<void*>(1):nullptr,0,&tid);check(th!=nullptr,"lifetime_fixture_thread");workers.push_back(std::make_unique<Handle>(th));return tid; };
    const auto tid=spawn();const auto ownBase=reinterpret_cast<uint64_t>(GetModuleHandleW(nullptr));
    emit("fixture_ready","\"pid\":"+std::to_string(GetCurrentProcessId())+",\"creation_filetime\":"+quote(std::to_string(created(GetCurrentProcess())))+",\"path\":"+quote(utf8(ownPath()))+",\"nonce\":"+quote(bytesHex(lifetimeFixtureAnchors.nonce.data(),32))+",\"ui_profile\":"+quote(name)+",\"fixture_address_translation\":true,\"arena\":"+quote(hex(b))+",\"resource\":"+quote(hex(e))+",\"holder\":"+quote(hex(holder))+",\"movie\":"+quote(hex(movie))+",\"manager\":"+quote(hex(u))+",\"component\":"+quote(hex(c))+",\"worker_tid\":"+std::to_string(tid)+",\"target_rva\":"+quote(hex(reinterpret_cast<uint64_t>(&LifetimeFixtureSite)-ownBase)));
    bool prepared=false;std::string line;
    while(std::getline(std::cin,line)) {
        if(line=="quit") break;
        if(line=="run"||line=="exception"||line=="foreign-single"||line=="foreign-break") {
            if(line!="run") raiseCode.store(line=="exception"?0xe0424242:line=="foreign-single"?EXCEPTION_SINGLE_STEP:EXCEPTION_BREAKPOINT);
            check(SetEvent(run)!=0,"lifetime_fixture_run");
        } else if(line=="prepare-burst") { if(prepared) throw Error("lifetime_burst_already_prepared");prepared=true;for(unsigned i=0;i<16;++i)spawn(true); }
        else if(line=="run-burst") { if(!prepared)throw Error("lifetime_burst_not_prepared");check(SetEvent(burst)!=0,"lifetime_fixture_burst"); }
        else if(line=="run-new") { spawn();check(SetEvent(run)!=0,"lifetime_fixture_new"); }
        else if(line=="unregister") put(dispatch,0);
        else if(line=="wrong-manager") put(e+0x100,u+8);
        else if(line=="wrong-register") lifetimeFixtureRegisters[1]=holder+8;
        else if(line=="empty-buttons") { put(g+0x28,g+0x28);put(g+0x30,g+0x28);dword(g+0x3c,0); }
        else if(line=="stale-holder") put(e+0x3a8,0x12345678);
        else if(line=="dirty") { const unsigned char one=1;bytes(g+0x38,&one,1); }
        else if(line=="snapshot") {
            std::ostringstream rows;rows<<'[';bool first=true;
            for(const auto& th:workers) {
                if(WaitForSingleObject(*th,0)==WAIT_OBJECT_0)continue;
                const auto old=SuspendThread(*th);check(old!=static_cast<DWORD>(-1),"lifetime_fixture_snapshot_suspend");const auto ctx=context(*th);
                check(ResumeThread(*th)==old+1,"lifetime_fixture_snapshot_resume");if(!first)rows<<',';first=false;
                rows<<"{\"thread_id\":"<<GetThreadId(*th)<<",\"registers\":"<<drJson(ctx)<<",\"suspend_count_before\":"<<old<<",\"eflags\":"<<quote(hex(ctx.EFlags))<<'}';
            }
            rows<<']';BOOL present=FALSE;check(CheckRemoteDebuggerPresent(GetCurrentProcess(),&present)!=0,"lifetime_fixture_debugger");
            emit("fixture_snapshot","\"debugger_present\":"+std::string(present?"true":"false")+",\"calls\":"+std::to_string(lifetimeFixtureCalls.load())+",\"handled_exceptions\":"+std::to_string(handledExceptions.load())+",\"own_site_exceptions\":"+std::to_string(ownedSiteExceptions.load())+",\"zero_dr_own_site_exceptions\":"+std::to_string(zeroDrOwnedSiteExceptions.load())+",\"threads\":"+rows.str());continue;
        } else if(line=="exit") { emit("fixture_exiting","\"exit_code\":0");ExitProcess(0); }
        else throw Error("unknown_lifetime_fixture_command");
        emit("fixture_command","\"command\":"+quote(line)+",\"workers\":"+std::to_string(workers.size()));
    }
    fixtureStop.store(true);SetEvent(run);SetEvent(burst);
    for(const auto& th:workers) check(WaitForSingleObject(*th,5000)==WAIT_OBJECT_0,"lifetime_fixture_join");
    VirtualFree(heap,0,MEM_RELEASE);VirtualFree(arena,0,MEM_RELEASE);return 0;
}
#endif

struct Args {
    std::map<std::wstring,std::wstring> options;
    explicit Args(int argc,wchar_t** argv) {
        for(int i=2;i<argc;i+=2) { if(i+1>=argc || std::wstring(argv[i]).rfind(L"--",0)!=0 || !options.emplace(argv[i],argv[i+1]).second) throw Error("invalid_or_duplicate_option"); }
    }
    std::wstring take(const wchar_t* key,const wchar_t* fallback=nullptr) {
        auto i=options.find(key); if(i==options.end()) { if(fallback) return fallback; throw Error("missing_required_option"); }
        auto v=i->second; options.erase(i); return v;
    }
    bool has(const wchar_t* key) const { return options.count(key)!=0; }
    void finished() { if(!options.empty()) throw Error("unknown_option"); }
};
struct Thread {
    Handle handle; DWORD id; uint64_t creation; uint64_t start;
    CONTEXT original{}; bool saved=false, modified=false, exited=false, frozen=false, rfOwned=false; DWORD priorRf=0;
    DWORD suspendBefore=0;
    std::string frozenPhase;
    bool disarmed=false,cleanupOwnConsumed=false,lateOwnProof=false;
    bool freezeDeferred=false;
    DWORD freezeError=0;
    explicit Thread(HANDLE h,DWORD tid,uint64_t entry) : handle(h),id(tid),creation(threadCreated(h)),start(entry) {}
};
struct Probe {
    DWORD pid=0, maxMs=2000, maxHits=8;
    uint64_t creation=0, base=0, target=0, holder=0, movie=0, anchorRva=0, dbgBreak=0, dbgBreakin=0;
    std::wstring expectedPath;
    std::string expectedHash, expectedNonce;
    std::string fixtureCleanupFault;
    std::string fixtureAttachFailure;
    bool attachReturnedFalse=false,failedAttachNoDebugger=false;
    bool ownedGame=false, handshake=false, attachedOnce=false, drModifiedOnce=false,drModificationAttempted=false;
    bool lifetimeProfile=false,lifetimeFixture=false,lifetimeInvalidated=false;
    unsigned lifetimeSamples=0;
    std::string uiProfile="resync-dialog";
    elite_ui_lifetime::ProfileId lifetimeId=elite_ui_lifetime::ProfileId::ResourceMovieBound;
    uint64_t lifetimeBase=0,lifetimeAnchorRva=0;
    DWORD startTimeoutMs=10000, ownerPid=0;
    uint64_t ownerCreation=0, uiOwner=0, resource=0;
    std::wstring ownerPath,startEvent;
    std::vector<uint64_t> ownerChain;
    size_t codeBefore=0;
    bool fixtureCancelAtInitial=false;
    bool fixtureCancelAtOwnedHit=false;
    bool fixtureCancelAtForeignException=false;
    bool fixtureFinalRestoreFaultUsed=false;
    bool fixtureAmbiguousSiteFaultUsed=false;
    std::vector<unsigned char> code;
    std::unique_ptr<Handle> file,process,cancel,armed,ownerProcess,go,ready;
    BY_HANDLE_FILE_INFORMATION fileIdentity{};
    std::map<DWORD,std::unique_ptr<Thread>> threads;
    std::map<std::pair<DWORD,uint64_t>,DWORD> preflightSuspendCounts;
    Log log;
    bool attached=false, initial=false, initialBreakpointConsumed=false, pending=false, targetExited=false, cleanupOk=true, detached=false, deadlineReached=false;
    DEBUG_EVENT event{}; DWORD continuation=DBG_CONTINUE;
    unsigned hits=0, events=0, restored=0, exitedModified=0, exceptionCount=0;
    unsigned cleanupDiscoveryCalls=0;
    unsigned rejectedHits=0;
    unsigned drainedDebugEvents=0,frozenThreads=0,resumedThreads=0,frozenThreadsExited=0;
    bool debugEventsDrained=false,queueQuiescent=false,suspendBalanceVerified=false,recoveryRequired=false;
    bool deliveryUncertain=false,disarmRegistersVerified=false;
    std::string cleanupPhase="disarm";
    Clock::time_point began{},lastHit{}; LARGE_INTEGER frequency{};
    std::string reason="not_started";

    ~Probe() { if(attached && !recoveryRequired) cleanup(); }

    std::string limits() const {
        return "\"product_eligible\":false,\"atomic_frame\":false,\"lifetime_proven\":false,\"game_attach_enabled\":"+
            std::string(ownedGame?"true":"false");
    }
    static std::unique_ptr<Handle> inherited(uint64_t raw,DWORD rights) {
        if(!raw || raw>=0x800000000000ULL) throw Error("invalid_inherited_handle");
        const auto source=reinterpret_cast<HANDLE>(raw); DWORD flags=0;
        check(GetHandleInformation(source,&flags)!=0 && (flags&HANDLE_FLAG_INHERIT)!=0,"inherited_handle_required");
        HANDLE duplicate=nullptr;
        check(DuplicateHandle(GetCurrentProcess(),source,GetCurrentProcess(),&duplicate,rights,FALSE,0)!=0,"inherited_handle_duplicate");
        return std::make_unique<Handle>(duplicate);
    }
    explicit Probe(Args& a,bool game=false) : ownedGame(game) {
        expectedNonce=utf8(a.take(L"--nonce")); outputNonce=expectedNonce;
        if(expectedNonce.size()!=64) throw Error("nonce_length"); unhex(expectedNonce);
        const auto session=a.take(L"--session-id",L""); outputSession=session.empty()?"":utf8(session);
        if(outputSession.size()>96 || std::any_of(outputSession.begin(),outputSession.end(),[](unsigned char c) {
            return !(c>='0'&&c<='9') && !(c>='a'&&c<='z') && !(c>='A'&&c<='Z') && c!='-' && c!='_';
        })) throw Error("invalid_session_id");
        handshake=a.has(L"--start-event");
        if(ownedGame && (!handshake || outputSession.empty())) throw Error("owned_game_handshake_required");
        uint64_t targetHandle=0,runnerHandle=0;
        if(handshake) {
            if(outputSession.empty()) throw Error("handshake_session_required");
            startEvent=a.take(L"--start-event");
            const std::wstring wanted=L"Local\\EliteUiProbe_"+std::wstring(expectedNonce.begin(),expectedNonce.begin()+32)+L"_go";
            if(startEvent!=wanted) throw Error("start_event_nonce_mismatch");
            const auto timeout=number(a.take(L"--start-timeout-ms",L"10000"));
            if(!timeout || timeout>10000) throw Error("start_timeout_bounds"); startTimeoutMs=static_cast<DWORD>(timeout);
            targetHandle=number(a.take(L"--target-handle")); runnerHandle=number(a.take(L"--owner-handle"));
            auto rawOwner=number(a.take(L"--owner-pid"));
            if(!rawOwner || rawOwner>MAXDWORD || rawOwner==GetCurrentProcessId()) throw Error("invalid_owner_pid"); ownerPid=static_cast<DWORD>(rawOwner);
            ownerCreation=number(a.take(L"--owner-creation")); if(!ownerCreation) throw Error("invalid_owner_creation");
            ownerPath=canonicalInput(a.take(L"--owner-path"));
        }
        auto rawPid=number(a.take(L"--pid")); if(rawPid==0 || rawPid>MAXDWORD || rawPid==GetCurrentProcessId()) throw Error("invalid_pid"); pid=static_cast<DWORD>(rawPid);
        creation=number(a.take(L"--expected-creation")); if(!creation) throw Error("invalid_creation");
        expectedPath=a.take(L"--expected-path"); const auto canonicalRequested=canonicalInput(expectedPath);
        expectedHash=utf8(a.take(L"--expected-sha256")); if(expectedHash.size()!=64) throw Error("sha256_length"); unhex(expectedHash);
        const uint64_t ownBase=reinterpret_cast<uint64_t>(GetModuleHandleW(nullptr));
        uint64_t rva=kGameSite;
        if(ownedGame) {
            if(expectedHash!=kGameHash) throw Error("owned_game_build_not_supported");
            uiProfile=utf8(a.take(L"--ui-owner-kind"));
            if(uiProfile=="resync-dialog") {
                holder=number(a.take(L"--expected-holder")); movie=number(a.take(L"--expected-movie"));
                uiOwner=number(a.take(L"--ui-owner")); resource=number(a.take(L"--expected-resource"));
                for(auto address:{uiOwner,resource,holder,movie}) if(!address || (address&7) || address>=0x800000000000ULL-0x500) throw Error("invalid_ui_owner_address");
                code=unhex(kGameGate); codeBefore=6;
            } else {
                try { lifetimeId=elite_ui_lifetime::profile_id(uiProfile); } catch(...) { throw Error("unsupported_ui_owner_profile"); }
                lifetimeProfile=true;const auto& p=elite_ui_lifetime::profile(lifetimeId);
                rva=p.site_rva;codeBefore=static_cast<size_t>(p.site_rva-p.gate_rva);code=elite_ui_lifetime::gate_bytes(lifetimeId);
            }
        } else if(a.has(L"--lifetime-profile")) {
#ifdef ELITE_UI_LIFETIME_FIXTURE
            uiProfile=utf8(a.take(L"--lifetime-profile"));
            try { lifetimeId=elite_ui_lifetime::profile_id(uiProfile); } catch(...) { throw Error("unsupported_fixture_lifetime_profile"); }
            lifetimeProfile=true;lifetimeFixture=true;
            rva=reinterpret_cast<uint64_t>(&LifetimeFixtureSite)-ownBase;
            // Fixed same-image fixture instruction, never caller-provided code.
            code=unhex("90");
#else
            throw Error("lifetime_fixture_not_built");
#endif
        } else {
            holder=number(a.take(L"--expected-holder")); movie=number(a.take(L"--expected-movie"));
            rva=number(a.take(L"--target-rva"));
            if(rva!=reinterpret_cast<uint64_t>(&FixtureReturnSite)-ownBase) throw Error("fixture_target_must_be_fixed_return_site");
            code=unhex(utf8(a.take(L"--expected-code"))); if(code.size()!=11) throw Error("fixture_code_length");
        }
        const uint64_t ms=number(a.take(L"--max-ms",L"2000")), limit=number(a.take(L"--max-hits",L"8"));
        if(ms<50 || ms>2000 || limit<1 || limit>8) throw Error("bounds_exceeded"); maxMs=static_cast<DWORD>(ms); maxHits=static_cast<DWORD>(limit);
        fixtureCleanupFault=ownedGame?"none":utf8(a.take(L"--fixture-cleanup-fault",L"none"));
        if(fixtureCleanupFault!="none" && fixtureCleanupFault!="discovery-first" && fixtureCleanupFault!="discovery-second" &&
           fixtureCleanupFault!="drain-event" && fixtureCleanupFault!="drain-timeout" && fixtureCleanupFault!="final-restore" && fixtureCleanupFault!="ambiguous-site") throw Error("invalid_fixture_cleanup_fault");
        fixtureAttachFailure=ownedGame?"none":utf8(a.take(L"--fixture-attach-failure",L"none"));
        if(fixtureAttachFailure!="none" && fixtureAttachFailure!="returned-false" && fixtureAttachFailure!="returned-false-query-failed") throw Error("invalid_fixture_attach_failure");
        const auto cancelAtInitial=ownedGame?0:number(a.take(L"--fixture-cancel-at-initial",L"0"));
        if(cancelAtInitial>1) throw Error("invalid_fixture_cancel_at_initial"); fixtureCancelAtInitial=cancelAtInitial==1;
        const auto cancelAtOwnedHit=ownedGame?0:number(a.take(L"--fixture-cancel-at-own-hit",L"0"));
        if(cancelAtOwnedHit>1) throw Error("invalid_fixture_cancel_at_own_hit"); fixtureCancelAtOwnedHit=cancelAtOwnedHit==1;
        const auto cancelAtForeign=ownedGame?0:number(a.take(L"--fixture-cancel-at-foreign-exception",L"0"));
        if(cancelAtForeign>1) throw Error("invalid_fixture_cancel_at_foreign_exception"); fixtureCancelAtForeignException=cancelAtForeign==1;
        a.finished();
        file=std::make_unique<Handle>(CreateFileW(expectedPath.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)); check(file->h!=INVALID_HANDLE_VALUE,"expected_file_open");
        if(canonical(*file)!=canonicalRequested) throw Error("path_reparse_or_noncanonical"); fileIdentity=info(*file);
        Handle own(CreateFileW(ownPath().c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)); check(own.h!=INVALID_HANDLE_VALUE,"own_file_open");
        if(!ownedGame && !sameFile(fileIdentity,info(own))) throw Error("fixture_mode_requires_exact_same_image");
        if(ownedGame && canonicalRequested.substr(canonicalRequested.find_last_of(L'\\')+1)!=L"elitedangerous64.exe") throw Error("owned_game_image_name_mismatch");
        if(sha256(*file)!=expectedHash) throw Error("file_sha256_mismatch");
        if(fileCode(*file,rva-codeBefore,code.size())!=code) throw Error("requested_code_mismatch");
        // CheckRemoteDebuggerPresent requires PROCESS_QUERY_INFORMATION; the
        // limited-information right alone is insufficient (ERROR_ACCESS_DENIED).
        if(handshake) {
            if(ownerPid==pid) throw Error("owner_must_differ_from_target");
            ownerProcess=inherited(runnerHandle,PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE);
            verifyOwner();
            process=inherited(targetHandle,PROCESS_QUERY_INFORMATION|PROCESS_VM_READ|SYNCHRONIZE);
        } else {
            process=std::make_unique<Handle>(OpenProcess(PROCESS_QUERY_INFORMATION|PROCESS_VM_READ|SYNCHRONIZE,FALSE,pid)); check(process->h!=nullptr,"open_process_denied");
        }
        verifyIdentity(); BOOL present=FALSE; check(CheckRemoteDebuggerPresent(*process,&present)!=0,"debugger_check"); if(present) throw Error("existing_debugger");
        USHORT pm=0,nm=0; check(IsWow64Process2(*process,&pm,&nm)!=0,"architecture_query"); if(pm!=IMAGE_FILE_MACHINE_UNKNOWN || nm!=IMAGE_FILE_MACHINE_AMD64) throw Error("target_not_native_amd64");
        Handle snapshot(CreateToolhelp32Snapshot(TH32CS_SNAPMODULE,pid)); check(snapshot.h!=INVALID_HANDLE_VALUE,"module_snapshot");
        MODULEENTRY32W first{}; first.dwSize=sizeof(first); check(Module32FirstW(snapshot,&first)!=0,"image_module_missing"); base=reinterpret_cast<uint64_t>(first.modBaseAddr);
        Handle mapped(CreateFileW(first.szExePath,GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)); check(mapped.h!=INVALID_HANDLE_VALUE,"module_file_open");
        if(!sameFile(fileIdentity,info(mapped))) throw Error("first_module_identity_mismatch"); target=base+rva; anchorRva=reinterpret_cast<uint64_t>(&fixtureAnchors)-ownBase;
        if(lifetimeProfile && ownedGame) {
            if(first.modBaseSize!=elite_ui_lifetime::kImageSize) throw Error("lifetime_image_size_changed");
            lifetimeBase=base;
        }
#ifdef ELITE_UI_LIFETIME_FIXTURE
        if(lifetimeFixture) lifetimeAnchorRva=reinterpret_cast<uint64_t>(&lifetimeFixtureAnchors)-ownBase;
#endif
        const uint64_t remoteNtdll=moduleBase(snapshot,L"ntdll.dll"), localNtdll=reinterpret_cast<uint64_t>(GetModuleHandleW(L"ntdll.dll"));
        auto breakFn=GetProcAddress(reinterpret_cast<HMODULE>(localNtdll),"DbgBreakPoint"); auto breakinFn=GetProcAddress(reinterpret_cast<HMODULE>(localNtdll),"DbgUiRemoteBreakin");
        check(breakFn && breakinFn,"ntdll_debug_exports_missing"); dbgBreak=remoteNtdll+reinterpret_cast<uint64_t>(breakFn)-localNtdll; dbgBreakin=remoteNtdll+reinterpret_cast<uint64_t>(breakinFn)-localNtdll;
        if(remote(*process,dbgBreak,8)!=std::vector<unsigned char>(reinterpret_cast<unsigned char*>(breakFn),reinterpret_cast<unsigned char*>(breakFn)+8) || remote(*process,dbgBreakin,16)!=std::vector<unsigned char>(reinterpret_cast<unsigned char*>(breakinFn),reinterpret_cast<unsigned char*>(breakinFn)+16)) throw Error("ntdll_breakin_bytes_mismatch");
        verifyCode(); verifyAnchors();
        const std::wstring prefix=L"Local\\EliteUiProbe_"+std::wstring(expectedNonce.begin(),expectedNonce.begin()+32);
        cancel=std::make_unique<Handle>(OpenEventW(SYNCHRONIZE,FALSE,(prefix+L"_cancel").c_str())); armed=std::make_unique<Handle>(OpenEventW(EVENT_MODIFY_STATE,FALSE,(prefix+L"_armed").c_str()));
        check(cancel->h && armed->h,"fixture_control_events_missing"); check(QueryPerformanceFrequency(&frequency)!=0,"qpc_frequency");
        if(handshake) {
            go=std::make_unique<Handle>(OpenEventW(SYNCHRONIZE,FALSE,startEvent.c_str()));
            ready=std::make_unique<Handle>(OpenEventW(EVENT_MODIFY_STATE,FALSE,(prefix+L"_ready").c_str()));
            check(go->h && ready->h,"handshake_events_missing");
        }
        log.add("ui_probe_identity","\"pid\":"+std::to_string(pid)+",\"creation_filetime\":"+quote(std::to_string(creation))+",\"path\":"+quote(utf8(canonical(*file)))+",\"sha256\":"+quote(expectedHash)+",\"base\":"+quote(hex(base))+",\"target\":"+quote(hex(target))+",\"code_hex\":"+quote(bytesHex(code.data(),code.size()))+",\"max_hits\":"+std::to_string(maxHits)+",\"max_ms\":"+std::to_string(maxMs)+",\"ui_profile\":"+quote(uiProfile)+",\"fixture_address_translation\":"+(lifetimeFixture?"true":"false")+","+limits());
    }
    void verifyIdentity() {
        if(WaitForSingleObject(*process,0)!=WAIT_TIMEOUT) throw Error("target_not_running");
        if(GetProcessId(*process)!=pid || created(*process)!=creation) throw Error("process_identity_changed");
        std::wstring p(32768,L'\0'); DWORD n=static_cast<DWORD>(p.size()); check(QueryFullProcessImageNameW(*process,0,p.data(),&n)!=0,"process_image_query"); p.resize(n);
        Handle image(CreateFileW(p.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)); check(image.h!=INVALID_HANDLE_VALUE,"process_image_open");
        if(canonical(image)!=canonical(*file) || !sameFile(info(image),fileIdentity) || !sameFile(info(*file),fileIdentity)) throw Error("process_file_changed");
    }
    void verifyOwner() {
        if(!ownerProcess || WaitForSingleObject(*ownerProcess,0)!=WAIT_TIMEOUT ||
            GetProcessId(*ownerProcess)!=ownerPid || created(*ownerProcess)!=ownerCreation) throw Error("runner_identity_or_liveness_mismatch");
        std::wstring p(32768,L'\0'); DWORD n=static_cast<DWORD>(p.size());
        check(QueryFullProcessImageNameW(*ownerProcess,0,p.data(),&n)!=0,"runner_image_query"); p.resize(n);
        if(canonicalInput(p)!=ownerPath) throw Error("runner_image_mismatch");
    }
    bool stopped(bool beforeAttach) {
        const DWORD cancelled=WaitForSingleObject(*cancel,0);
        if(cancelled==WAIT_OBJECT_0) { reason=beforeAttach?"cancelled_before_attach":"cancelled"; return true; }
        if(cancelled!=WAIT_TIMEOUT) throw Error("cancel_event_wait_failed",GetLastError());
        if(handshake) {
            const DWORD ownerState=WaitForSingleObject(*ownerProcess,0);
            if(ownerState==WAIT_OBJECT_0) { reason=beforeAttach?"owner_ended_before_attach":"owner_ended"; return true; }
            if(ownerState!=WAIT_TIMEOUT) throw Error("owner_liveness_unknown",GetLastError());
        }
        return false;
    }
    bool awaitStart() {
        if(!handshake) return true;
        if(stopped(true)) return false;
        verifyOwner(); verifyIdentity(); verifyCode(); verifyAnchors();
        check(SetEvent(*ready)!=0,"ready_event_signal_failed");
        log.add("ui_probe_ready","\"identity_code_owner_preflight_verified\":"+std::string(lifetimeProfile?"false":"true")+
            ",\"identity_code_runner_preflight_verified\":true,\"ui_owner_validation\":"+quote(lifetimeProfile?"deferred_to_exact_owned_hit":"preflight_owner_chain")+",\"thread_context_modified\":false");
        const auto start=Clock::now();
        HANDLE waits[]={*cancel,*ownerProcess,*go};
        while(true) {
            if(stopped(true)) return false;
            const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-start).count();
            if(elapsed>=startTimeoutMs) { reason="start_timeout"; return false; }
            const DWORD readyGo=WaitForSingleObject(*go,0);
            if(readyGo==WAIT_OBJECT_0) {
                if(stopped(true)) return false;
                verifyOwner(); verifyIdentity(); verifyCode(); verifyAnchors(); return true;
            }
            if(readyGo!=WAIT_TIMEOUT) throw Error("start_event_wait_failed",GetLastError());
            const DWORD waited=WaitForMultipleObjects(3,waits,FALSE,static_cast<DWORD>(std::min<int64_t>(10,startTimeoutMs-elapsed)));
            if(waited==WAIT_FAILED) throw Error("handshake_wait_failed",GetLastError());
        }
    }
    void verifyCode() { if(remote(*process,target-codeBefore,code.size())!=code) throw Error("remote_code_mismatch"); }
    void verifyAnchors() {
        if(lifetimeProfile) {
#ifdef ELITE_UI_LIFETIME_FIXTURE
            if(lifetimeFixture) {
                const auto a=value<LifetimeFixtureAnchors>(*process,base+lifetimeAnchorRva);
                if(bytesHex(a.nonce.data(),32)!=expectedNonce || a.profile!=static_cast<uint64_t>(lifetimeId) || !a.arena || (a.arena&0xffff)) throw Error("lifetime_fixture_anchor_mismatch");
                if(lifetimeBase && lifetimeBase!=a.arena) throw Error("lifetime_fixture_arena_changed");
                lifetimeBase=a.arena;
            }
#endif
            // There is no caller-supplied Resource/holder seed. Registration
            // and owner relationships are checked from scratch at each hit.
            return;
        }
        if(ownedGame) {
            const auto n0=value<uint64_t>(*process,uiOwner), aux=value<uint64_t>(*process,uiOwner+0x20);
            const auto wrapper=value<uint64_t>(*process,uiOwner+0x88), e=value<uint64_t>(*process,uiOwner+0xb0), h=value<uint64_t>(*process,uiOwner+0x108);
            if(n0!=base+0x528dcb8 || aux!=base+0x528dd28 || wrapper!=base+0x55dba70 || e!=resource || !h || (h&7) || h>=0x800000000000ULL-0x20) throw Error("current_ui_owner_profile_mismatch");
            const auto h0=value<uint64_t>(*process,h), he=value<uint64_t>(*process,h+8), ha=value<uint64_t>(*process,h+0x10);
            const auto e0=value<uint64_t>(*process,resource), eh=value<uint64_t>(*process,resource+0x3a8);
            const auto hv=value<uint64_t>(*process,holder), hm=value<uint64_t>(*process,holder+0x18), mv=value<uint64_t>(*process,movie);
            if(h0!=base+0x55dbd30 || he!=resource || ha!=base+0x55df9b0 || e0!=base+0x55dc548 || eh!=holder ||
                hv!=base+0x51143f0 || hm!=movie || mv!=base+0x4dec350) throw Error("current_ui_owner_chain_mismatch");
            const std::vector<uint64_t> current={uiOwner,n0,aux,wrapper,resource,h,h0,he,ha,e0,holder,hv,movie,mv};
            if(!ownerChain.empty() && current!=ownerChain) throw Error("current_ui_owner_chain_changed");
            if(value<uint64_t>(*process,uiOwner+0xb0)!=resource || value<uint64_t>(*process,uiOwner+0x108)!=h ||
                value<uint64_t>(*process,resource+0x3a8)!=holder || value<uint64_t>(*process,holder+0x18)!=movie) throw Error("current_ui_owner_chain_changed_during_read");
            ownerChain=current; return;
        }
        const auto a=value<Anchors>(*process,base+anchorRva);
        if(bytesHex(a.nonce.data(),32)!=expectedNonce || a.holder!=holder || a.movie!=movie) throw Error("fixture_anchor_mismatch");
        if(value<uint64_t>(*process,holder+0x18)!=movie || value<uint64_t>(*process,movie)!=kMovieMarker) throw Error("fixture_owner_chain_mismatch");
    }
    bool preflightThreads() {
        threadPreflightStarted=true;
        Handle snapshot(CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD,0)); check(snapshot.h!=INVALID_HANDLE_VALUE,"preflight_thread_snapshot");
        THREADENTRY32 e{}; e.dwSize=sizeof(e); check(Thread32First(snapshot,&e)!=0,"preflight_thread_first");
        size_t count=0;
        do {
            if(stopped(true)) return false;
            if(e.th32OwnerProcessID!=pid) continue;
            if(++count>kThreadLimit) throw Error("thread_limit");
            Handle h(OpenThread(THREAD_GET_CONTEXT|THREAD_SUSPEND_RESUME|THREAD_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,FALSE,e.th32ThreadID));
            check(h.h!=nullptr,"preflight_thread_open");
            if(GetProcessIdOfThread(h)!=pid || GetThreadId(h)!=e.th32ThreadID) throw Error("preflight_thread_owner_changed");
            const uint64_t identity=threadCreated(h);
            const DWORD previous=SuspendThread(h); check(previous!=static_cast<DWORD>(-1),"preflight_thread_suspend");
            CONTEXT c{};
            try { c=context(h); }
            catch(...) {
                const DWORD resumed=ResumeThread(h);
                const DWORD error=resumed==static_cast<DWORD>(-1)?GetLastError():0;
                if(resumed==static_cast<DWORD>(-1) || resumed!=previous+1) cleanupIssue("preflight_resume_failed",error);
                log.add("ui_probe_thread_preflight","\"thread_id\":"+std::to_string(e.th32ThreadID)+",\"creation_filetime\":"+quote(std::to_string(identity))+
                    ",\"suspend_count_before\":"+std::to_string(previous)+",\"resume_prior_count\":"+std::to_string(resumed)+
                    ",\"context_available\":false,\"suspend_count_restored\":"+(resumed==previous+1?"true":"false"));
                throw;
            }
            const DWORD resumed=ResumeThread(h);
            const bool balanced=resumed!=static_cast<DWORD>(-1) && resumed==previous+1;
            log.add("ui_probe_thread_preflight","\"thread_id\":"+std::to_string(e.th32ThreadID)+",\"creation_filetime\":"+quote(std::to_string(identity))+
                ",\"suspend_count_before\":"+std::to_string(previous)+",\"resume_prior_count\":"+std::to_string(resumed)+
                ",\"remaining_suspend_count\":"+(balanced?std::to_string(previous):"null")+",\"context_available\":true,\"registers\":"+drJson(c)+
                ",\"rip\":"+quote(hex(c.Rip))+",\"eflags\":"+quote(hex(c.EFlags))+",\"debug_state_conflict\":"+(conflicted(c)?"true":"false")+
                ",\"suspend_count_restored\":"+(balanced?"true":"false")+",\"exception_delivery_verified\":false");
            if(resumed==static_cast<DWORD>(-1) || resumed!=previous+1) { cleanupOk=false; throw Error("preflight_suspend_count_not_restored"); }
            preflightSuspendCounts[{e.th32ThreadID,identity}]=previous;
            if(conflicted(c)) throw Error("existing_debug_register_or_trap_flag");
        } while(Thread32Next(snapshot,&e));
        // Thread creation or a concurrent debug-state change after this scan is
        // checked again while processing the stopped attach/new-thread events.
        return true;
    }
    Thread& addThread(DWORD tid,HANDLE eventHandle,uint64_t start) {
        auto known=threads.find(tid); if(known!=threads.end()) { if(known->second->exited) throw Error("thread_id_reuse"); return *known->second; }
        if(threads.size()>=kThreadLimit) throw Error("thread_limit");
        HANDLE duplicate=nullptr; check(DuplicateHandle(GetCurrentProcess(),eventHandle,GetCurrentProcess(),&duplicate,0,FALSE,DUPLICATE_SAME_ACCESS)!=0,"thread_handle_duplicate");
        auto thread=std::make_unique<Thread>(duplicate,tid,start);
        if(GetProcessIdOfThread(thread->handle)!=pid || GetThreadId(thread->handle)!=tid) throw Error("thread_owner_mismatch");
        auto* result=thread.get(); threads.emplace(tid,std::move(thread)); return *result;
    }
    void save(Thread& t) {
        if(t.saved || t.exited) return;
        if(threadCreated(t.handle)!=t.creation || GetProcessIdOfThread(t.handle)!=pid) throw Error("thread_identity_changed");
        const auto c=context(t.handle); if(conflicted(c)) throw Error("existing_debug_register_or_trap_flag");
        t.original=c; t.saved=true;
        log.add("ui_probe_thread_saved","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+",\"registers\":"+drJson(c));
    }
    void arm(Thread& t) {
        save(t); CONTEXT c=t.original; c.ContextFlags=CONTEXT_DEBUG_REGISTERS; c.Dr0=target; c.Dr7|=1; t.modified=true;
        drModificationAttempted=true;
        drWriteAttempted=true;
        check(SetThreadContext(t.handle,&c)!=0,"arm_thread_failed");
        drModifiedOnce=true;
        drWriteSucceeded=true;
        const auto actual=context(t.handle); if(!sameArmedDr(actual,c)) throw Error("armed_context_not_exact");
        const auto previous=preflightSuspendCounts.find({t.id,t.creation});
        log.add("ui_probe_thread_armed","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
            ",\"registers\":"+drJson(actual)+",\"rip\":"+quote(hex(actual.Rip))+",\"eflags\":"+quote(hex(actual.EFlags))+
            ",\"preflight_suspend_count\":"+(previous==preflightSuspendCounts.end()?"null":std::to_string(previous->second))+
            ",\"verified\":true,\"exception_delivery_verified\":false");
    }
    void closeEventFile() {
        HANDLE f=nullptr; if(event.dwDebugEventCode==CREATE_PROCESS_DEBUG_EVENT) f=event.u.CreateProcessInfo.hFile; if(event.dwDebugEventCode==LOAD_DLL_DEBUG_EVENT) f=event.u.LoadDll.hFile;
        if(f) CloseHandle(f);
    }
    void continueEvent() {
        if(!pending) return;
        check(ContinueDebugEvent(event.dwProcessId,event.dwThreadId,continuation)!=0,"continue_debug_event_failed"); pending=false;
    }
    bool isOwnedHit(Thread& t,const CONTEXT& c) const {
        const auto& x=event.u.Exception;
        return t.modified && x.dwFirstChance && x.ExceptionRecord.ExceptionCode==EXCEPTION_SINGLE_STEP && reinterpret_cast<uint64_t>(x.ExceptionRecord.ExceptionAddress)==target && c.Rip==target && c.Dr0==target && (c.Dr6&1)!=0;
    }
    bool isInitialBreakpoint(const Thread& t) const {
        if(initial || event.dwProcessId!=pid || event.dwDebugEventCode!=EXCEPTION_DEBUG_EVENT) return false;
        const auto& x=event.u.Exception;
        return x.dwFirstChance && x.ExceptionRecord.ExceptionCode==EXCEPTION_BREAKPOINT &&
            reinterpret_cast<uint64_t>(x.ExceptionRecord.ExceptionAddress)==dbgBreak && t.start==dbgBreakin;
    }
    void resumeOwnedHit(Thread& t,const CONTEXT& c) {
        CONTEXT resume=c; resume.ContextFlags=CONTEXT_CONTROL|CONTEXT_DEBUG_REGISTERS;
        t.priorRf=c.EFlags&kResumeFlag; t.rfOwned=true; resume.EFlags|=kResumeFlag; resume.Dr6&=~1ULL;
        check(SetThreadContext(t.handle,&resume)!=0,"resume_flag_failed");
    }
    void markExited(Thread& t,const char* method,DWORD exitCode=0,bool knownCode=false) {
        if(t.exited) return;
        t.exited=true;
        if(t.modified) ++exitedModified;
        log.add("ui_probe_thread_exited","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
            ",\"was_modified\":"+std::string(t.modified?"true":"false")+",\"saved\":"+std::string(t.saved?"true":"false")+
            ",\"private_suspend_held\":"+std::string(t.frozen?"true":"false")+",\"private_suspend_phase\":"+quote(t.frozenPhase)+",\"method\":"+quote(method)+
            ",\"exit_code\":"+(knownCode?std::to_string(exitCode):"null"));
    }
    std::string lifetimeEvidence(const elite_ui_lifetime::Result& result) const {
        std::ostringstream out;out<<"[";bool first=true;
        for(const auto& d:result.dependencies) {
            if(!first)out<<',';first=false;const auto& r=d.request;
            const char* origin=r.origin==elite_ui_lifetime::Origin::Module?"module":r.origin==elite_ui_lifetime::Origin::PointerSlot?"pointer_slot":r.origin==elite_ui_lifetime::Origin::AnchoredHeap?"anchored_heap":"hit_register";
            out<<"{\"origin\":"<<quote(origin)<<",\"address\":"<<quote(hex(r.address))<<",\"bytes\":"<<r.size
               <<",\"owner_slot\":"<<quote(hex(r.owner_slot))<<",\"owner\":"<<quote(hex(r.owner))<<",\"span\":"<<r.span
               <<",\"register_source\":"<<quote(r.reg==elite_ui_lifetime::RegisterSource::Rcx?"rcx":r.reg==elite_ui_lifetime::RegisterSource::Rdi?"rdi":"none")
               <<",\"hex\":"<<quote(bytesHex(d.bytes.data(),d.bytes.size()))<<'}';
        }
        out<<']';return out.str();
    }
    void lifetimeHit(Thread& thread,const CONTEXT& ctx) {
        using namespace elite_ui_lifetime;
        ++lifetimeSamples;
        const auto monotonic=[] { return static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count()); };
        const auto deadline=static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>((began+std::chrono::milliseconds(maxMs)).time_since_epoch()).count());
        Registers registers{ctx.Rip,ctx.Rax,ctx.Rcx,ctx.Rdx,ctx.Rbx,ctx.Rsi,ctx.Rdi,ctx.R15};
        if(lifetimeFixture) registers.rip=lifetimeBase+profile(lifetimeId).site_rva;
        auto read=[&](const ReadRequest& request) {
            if(stopped(false)) throw Error("lifetime_cancelled_during_read");
            if(WaitForSingleObject(*process,0)!=WAIT_TIMEOUT) throw Error("lifetime_target_ended_during_read");
            if(request.origin==Origin::Module && ownedGame) {
                uint64_t cursor=request.address;
                while(cursor<request.address+request.size) {
                    MEMORY_BASIC_INFORMATION mapping{};check(VirtualQueryEx(*process,reinterpret_cast<void*>(cursor),&mapping,sizeof(mapping))==sizeof(mapping),"lifetime_module_mapping_query");
                    if(mapping.Type!=MEM_IMAGE||reinterpret_cast<uint64_t>(mapping.AllocationBase)!=base) throw Error("lifetime_module_not_main_image");
                    const auto end=reinterpret_cast<uint64_t>(mapping.BaseAddress)+mapping.RegionSize;
                    if(end<=cursor) throw Error("lifetime_module_mapping_overflow");cursor=std::min(end,request.address+request.size);
                }
            }
            return remote(*process,request.address,static_cast<size_t>(request.size));
        };
        auto result=observe(lifetimeId,kGameHash,lifetimeBase,registers,read,monotonic,{4096,1048576,deadline});
        const auto evidence=lifetimeEvidence(result);
        // Formatting and host checks consume the same observation deadline.
        // A valid decoder result is never returned after cancel or identity loss.
        std::string hostError;
        try { verifyIdentity();verifyCode();verifyAnchors();if(handshake)verifyOwner(); }
        catch(const Error& error) {hostError=error.what();}
        if(stopped(false)) hostError="cancelled_during_lifetime_observation";
        if(monotonic()>=deadline) hostError="lifetime_observation_deadline_exceeded";
        const std::string context="\"ui_profile\":"+quote(uiProfile)+",\"event_source\":\"hardware_execute_breakpoint\",\"fixture_address_translation\":"+(lifetimeFixture?"true":"false")+
            ",\"profile_site_rva\":"+quote(hex(profile(lifetimeId).site_rva))+",\"decoder_module_base\":"+quote(hex(lifetimeBase))+
            ",\"thread_id\":"+std::to_string(thread.id)+",\"thread_creation_filetime\":"+quote(std::to_string(thread.creation))+
            ",\"rip\":"+quote(hex(ctx.Rip))+",\"registers\":{\"rax\":"+quote(hex(ctx.Rax))+",\"rcx\":"+quote(hex(ctx.Rcx))+
            ",\"rdx\":"+quote(hex(ctx.Rdx))+",\"rbx\":"+quote(hex(ctx.Rbx))+",\"rsi\":"+quote(hex(ctx.Rsi))+",\"rdi\":"+quote(hex(ctx.Rdi))+",\"r15\":"+quote(hex(ctx.R15))+"}"+
            ",\"read_count\":"+std::to_string(result.read_count)+",\"read_bytes\":"+std::to_string(result.byte_count)+",\"raw_dependencies\":"+evidence+
            ",\"generation_verified\":false,\"aba_excluded\":false,\"global_uniqueness_verified\":false,\"active_input_owner_verified\":false,\"input_delivery_verified\":false,\"modal_order_verified\":false,"+limits();
        if(!result.accepted||!hostError.empty()) {
            lifetimeInvalidated=true;reason="lifetime_observation_invalidated";
            log.add("ui_lifetime_invalidated","\"reason\":"+quote(hostError.empty()?result.error:hostError)+",\"sample\":"+std::to_string(lifetimeSamples)+",\"caller_invalidate_tracked_bindings_required\":true,\"candidate\":null,\"restoration_status\":\"pending_cleanup\","+context);
            return;
        }
        const auto& observation=result.observation;
        std::ostringstream components;components<<'[';bool first=true;
        for(const auto& component:observation.registered_components) {
            if(!first)components<<',';first=false;
            components<<"{\"component\":"<<quote(hex(component.component))<<",\"manager\":"<<quote(hex(component.manager))
                <<",\"handle\":"<<quote(hex(component.handle))<<",\"handle_slot\":"<<quote(hex(component.handle_slot))<<",\"manager_slot\":"<<quote(hex(component.manager_slot))
                <<",\"group_id\":"<<component.group_id<<",\"vector_index\":"<<component.vector_index<<",\"raw_handle\":"<<quote(hex(component.raw_handle))<<'}';
        }components<<']';
        std::ostringstream resources;resources<<'[';first=true;
        for(const auto& r:observation.resources) {
            if(!first)resources<<',';first=false;
            resources<<"{\"resource\":"<<quote(hex(r.address))<<",\"node\":"<<quote(hex(r.node))<<",\"mask\":"<<quote(hex(r.mask))
                <<",\"holder\":"<<quote(hex(r.holder))<<",\"movie\":"<<quote(hex(r.movie))<<",\"metadata\":"<<quote(hex(r.metadata))<<",\"priority\":"<<r.priority
                <<",\"order_value\":"<<r.order_value<<",\"gate478\":"<<static_cast<unsigned>(r.gate478)<<",\"gate47c\":"<<static_cast<unsigned>(r.gate47c)
                <<",\"target_mask_set\":"<<(r.target_mask_set?"true":"false")<<",\"passes_resource_dispatch_gate\":"<<(r.passes_resource_dispatch_gate?"true":"false")<<'}';
        }resources<<']';
        if(stopped(false)||monotonic()>=deadline) {
            lifetimeInvalidated=true;reason="lifetime_observation_invalidated";
            log.add("ui_lifetime_invalidated","\"reason\":\"lifetime_observation_cancelled_or_expired_before_commit\",\"sample\":"+std::to_string(lifetimeSamples)+",\"caller_invalidate_tracked_bindings_required\":true,\"candidate\":null,\"restoration_status\":\"pending_cleanup\","+context);return;
        }
        LARGE_INTEGER qpc{};check(QueryPerformanceCounter(&qpc)!=0,"qpc_failed");
        const auto now=std::chrono::steady_clock::now();const auto interval=hits?std::chrono::duration_cast<std::chrono::nanoseconds>(now-lastHit).count():0;lastHit=now;++hits;
        log.add("ui_probe_hit","\"hit\":"+std::to_string(hits)+",\"sample\":"+std::to_string(lifetimeSamples)+",\"owner_validated\":true,\"owner_validation_scope\":\"current_exact_ui_descriptor_dispatch_and_typed_backlinks\",\"caller_invalidate_tracked_bindings_required\":false,\"registry_membership_verified\":true,\"all_group_pairs_read\":true,\"dependency_recheck_complete\":true,\"timing_includes_debugger_pause\":true,\"qpc\":"+quote(std::to_string(qpc.QuadPart))+
            ",\"qpc_frequency\":"+quote(std::to_string(frequency.QuadPart))+",\"observed_interval_ns\":"+(hits>1?std::to_string(interval):"null")+
            ",\"component\":"+quote(hex(observation.component))+",\"manager\":"+quote(hex(observation.manager))+",\"resource\":"+quote(hex(observation.resource))+
            ",\"holder\":"+quote(hex(observation.holder))+",\"movie\":"+quote(hex(observation.movie))+",\"group\":"+quote(hex(observation.group))+
            ",\"retire_existing_binding\":"+(observation.retire_existing_binding?"true":"false")+",\"initialization_complete\":false,\"settled\":"+(observation.settled?"true":"false")+
            ",\"target_count\":"+std::to_string(observation.target_count)+",\"registered_components\":"+components.str()+",\"resources\":"+resources.str()+","+context);
        if(hits<maxHits)resumeOwnedHit(thread,ctx);
    }
    void handleEvent() {
        if(event.dwProcessId!=pid) throw Error("unexpected_debug_process");
        continuation=event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT?DBG_EXCEPTION_NOT_HANDLED:DBG_CONTINUE;
        closeEventFile();
        if(event.dwDebugEventCode==CREATE_PROCESS_DEBUG_EVENT) {
            if(reinterpret_cast<uint64_t>(event.u.CreateProcessInfo.lpBaseOfImage)!=base || created(event.u.CreateProcessInfo.hProcess)!=creation) throw Error("debug_event_identity_mismatch");
            addThread(event.dwThreadId,event.u.CreateProcessInfo.hThread,reinterpret_cast<uint64_t>(event.u.CreateProcessInfo.lpStartAddress));
        } else if(event.dwDebugEventCode==CREATE_THREAD_DEBUG_EVENT) {
            auto& t=addThread(event.dwThreadId,event.u.CreateThread.hThread,reinterpret_cast<uint64_t>(event.u.CreateThread.lpStartAddress));
            if(initial) arm(t);
        } else if(event.dwDebugEventCode==EXIT_THREAD_DEBUG_EVENT) {
            auto it=threads.find(event.dwThreadId); if(it!=threads.end()) markExited(*it->second,"debug_event",event.u.ExitThread.dwExitCode,true);
        } else if(event.dwDebugEventCode==EXIT_PROCESS_DEBUG_EVENT) {
            targetExited=true; reason="target_exited";
            log.add("ui_probe_target_exit","\"exit_code\":"+std::to_string(event.u.ExitProcess.dwExitCode));
        } else if(event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT) {
            auto it=threads.find(event.dwThreadId); if(it==threads.end()) throw Error("exception_thread_unknown");
            auto& t=*it->second; const auto c=context(t.handle); const auto& x=event.u.Exception;
            if(isInitialBreakpoint(t)) {
                continuation=DBG_CONTINUE; initialBreakpointConsumed=true; verifyIdentity(); verifyCode(); verifyAnchors();
                for(auto& pair:threads) save(*pair.second);
                for(auto& pair:threads) if(!pair.second->exited) arm(*pair.second);
                initial=true;
                log.add("ui_probe_armed","\"initial_breakpoint_verified\":true,\"threads\":"+std::to_string(threads.size())+","+limits());
            } else if(isOwnedHit(t,c)) {
                // Once ownership is proven, even rejected observations consume
                // our exception after restoring DRs; it is not a target fault.
                if((c.Dr6&kMeaningfulDr6)!=1 || (c.EFlags&kTrapFlag)) throw Error("mixed_debug_exception");
                continuation=DBG_CONTINUE;
                if(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-began).count()>=maxMs) { deadlineReached=true; return; }
                CONTEXT expected=t.original; expected.Dr0=target; expected.Dr7|=1; expected.Dr6=c.Dr6;
                if(!sameArmedDr(c,expected)) {
                    log.add("ui_probe_register_mismatch","\"actual\":"+drJson(c)+",\"expected\":"+drJson(expected));
                    throw Error("armed_registers_changed");
                }
                verifyIdentity(); verifyCode(); verifyAnchors();
                if(lifetimeProfile) {
                    try { lifetimeHit(t,c); }
                    catch(const Error&) { throw; }
                    catch(...) { throw Error("lifetime_observation_host_exception"); }
                    return;
                }
                if(c.Rdi!=holder && (ownedGame || handshake)) {
                    ++rejectedHits;
                    log.add("ui_probe_hit_rejected","\"reason\":\"other_holder_at_owned_site\",\"rejected_hit\":"+std::to_string(rejectedHits)+
                        ",\"thread_id\":"+std::to_string(t.id)+",\"rip\":"+quote(hex(c.Rip))+",\"rdi\":"+quote(hex(c.Rdi))+
                        ",\"rbx\":"+quote(hex(c.Rbx))+",\"foreign_holder_dereferenced\":false,"+limits());
                    if(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-began).count()>=maxMs) { deadlineReached=true; return; }
                    if(rejectedHits>=256) { reason="rejected_hit_limit"; return; }
                    resumeOwnedHit(t,c); return;
                }
                if(c.Rdi!=holder || c.Rbx!=holder+0x70 || value<uint64_t>(*process,c.Rdi+0x18)!=movie) throw Error("hit_owner_register_mismatch");
                const uint32_t recursion=value<uint32_t>(*process,c.Rbx+0x38);
                if(!recursion || recursion>1024) throw Error("hit_lock_count_not_positive");
                if(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-began).count()>=maxMs) { deadlineReached=true; return; }
                LARGE_INTEGER qpc{}; check(QueryPerformanceCounter(&qpc)!=0,"qpc_failed");
                const auto now=Clock::now(); const auto interval=hits?std::chrono::duration_cast<std::chrono::nanoseconds>(now-lastHit).count():0; lastHit=now; ++hits;
                log.add("ui_probe_hit","\"hit\":"+std::to_string(hits)+",\"thread_id\":"+std::to_string(t.id)+",\"thread_creation_filetime\":"+quote(std::to_string(t.creation))+",\"qpc\":"+quote(std::to_string(qpc.QuadPart))+",\"qpc_frequency\":"+quote(std::to_string(frequency.QuadPart))+",\"observed_interval_ns\":"+(hits>1?std::to_string(interval):"null")+",\"rip\":"+quote(hex(c.Rip))+",\"holder\":"+quote(hex(c.Rdi))+",\"lock_address\":"+quote(hex(c.Rbx))+",\"movie\":"+quote(hex(movie))+",\"lock_count\":"+std::to_string(recursion)+",\"owner_validated\":true,\"timing_includes_debugger_pause\":true,"+limits());
                if(hits<maxHits) {
                    resumeOwnedHit(t,c);
                }
            } else {
                ++exceptionCount;
                log.add("ui_probe_exception_forwarded","\"thread_id\":"+std::to_string(t.id)+",\"code\":"+quote(hex(x.ExceptionRecord.ExceptionCode))+",\"address\":"+quote(hex(reinterpret_cast<uint64_t>(x.ExceptionRecord.ExceptionAddress)))+",\"first_chance\":"+std::string(x.dwFirstChance?"true":"false")+",\"continue_status\":\"DBG_EXCEPTION_NOT_HANDLED\"");
                if(!x.dwFirstChance) reason="target_unhandled_exception";
            }
        }
    }
    void cleanupIssue(const char* why,DWORD win32=0) noexcept {
        cleanupOk=false;
        try { log.add("ui_probe_cleanup_error","\"reason\":"+quote(why)+",\"win32\":"+std::to_string(win32)); } catch (...) {}
    }
    void fixtureWitness(const wchar_t* suffix) noexcept {
        if(ownedGame) return;
        const auto name=L"Local\\EliteUiProbe_"+std::wstring(expectedNonce.begin(),expectedNonce.begin()+32)+suffix;
        Handle witness(OpenEventW(EVENT_MODIFY_STATE,FALSE,name.c_str()));
        if(witness.h) SetEvent(witness);
    }
    void freeze(Thread& t) {
        if(t.exited || t.frozen) return;
        const DWORD state=WaitForSingleObject(t.handle,0);
        if(state==WAIT_OBJECT_0) { markExited(t,"held_handle_signaled"); return; }
        if(state!=WAIT_TIMEOUT) { cleanupIssue("thread_liveness_unknown",GetLastError()); return; }
        const DWORD old=SuspendThread(t.handle);
        if(old==static_cast<DWORD>(-1)) {
            const DWORD error=GetLastError();
            if(WaitForSingleObject(t.handle,0)==WAIT_OBJECT_0) markExited(t,"held_handle_signaled");
            else {
                // A terminating thread can reject SuspendThread before its
                // EXIT_THREAD event is continued. Accept only that later exit
                // proof; a still-live unresolved thread prevents detachment.
                t.freezeDeferred=true;t.freezeError=error;
                log.add("ui_probe_thread_freeze_deferred","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                    ",\"phase\":"+quote(cleanupPhase)+",\"win32\":"+std::to_string(error)+",\"resolved\":false");
            }
        }
        else {
            t.frozen=true; t.suspendBefore=old;t.frozenPhase=cleanupPhase; ++frozenThreads;
            log.add("ui_probe_thread_frozen","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                ",\"phase\":"+quote(t.frozenPhase)+",\"suspend_count_before\":"+std::to_string(old)+",\"private_increment\":1");
        }
    }
    void discoverForCleanup() {
        // Faults are available only after the exact own-fixture attach gate.
        // They exercise the same Error path as a failed thread snapshot/open.
        ++cleanupDiscoveryCalls;
        if((fixtureCleanupFault=="discovery-first" && cleanupDiscoveryCalls==1) ||
           (fixtureCleanupFault=="discovery-second" && cleanupDiscoveryCalls==2))
            throw Error("fixture_cleanup_discovery_failed",ERROR_ACCESS_DENIED);
        Handle snap(CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD,0)); check(snap.h!=INVALID_HANDLE_VALUE,"cleanup_thread_snapshot");
        THREADENTRY32 e{}; e.dwSize=sizeof(e); check(Thread32First(snap,&e)!=0,"cleanup_thread_first");
        do {
            if(e.th32OwnerProcessID!=pid || threads.count(e.th32ThreadID)) continue;
            Handle h(OpenThread(THREAD_GET_CONTEXT|THREAD_SET_CONTEXT|THREAD_SUSPEND_RESUME|THREAD_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,FALSE,e.th32ThreadID));
            if(!h.h) { if(GetLastError()==ERROR_INVALID_PARAMETER) continue; throw Error("cleanup_new_thread_open",GetLastError()); }
            auto& t=addThread(e.th32ThreadID,h,0); freeze(t);
        } while(Thread32Next(snap,&e));
    }
    void drainBeforeRestore(bool afterRelease=false) {
        const auto start=Clock::now();
        while(true) {
            if(fixtureCleanupFault=="drain-timeout") throw Error("fixture_cleanup_drain_timeout");
            if(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-start).count()>500 || drainedDebugEvents>=512)
                throw Error("cleanup_drain_bound");
            if(!pending) {
                if(!WaitForDebugEventEx(&event,20)) {
                    if(GetLastError()!=ERROR_SEM_TIMEOUT) throw Error("cleanup_drain_wait_failed",GetLastError());
                    if(std::any_of(threads.begin(),threads.end(),[](const auto& p) { return !p.second->exited && p.second->freezeDeferred; })) continue;
                    if(afterRelease && std::any_of(threads.begin(),threads.end(),[](const auto& p) { return !p.second->exited && p.second->lateOwnProof; })) continue;
                    if(afterRelease) debugEventsDrained=true;
                    return;
                }
                pending=true; continuation=event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT?DBG_EXCEPTION_NOT_HANDLED:DBG_CONTINUE;
                closeEventFile();
            }
            if(fixtureCleanupFault=="drain-event") throw Error("fixture_cleanup_drain_event_failed");
            if(event.dwProcessId!=pid) throw Error("cleanup_debug_process_mismatch");
            ++drainedDebugEvents;
            bool own=false;
            std::string classification="non_exception";
            std::string exceptionEvidence;
            uint64_t tc=0;
            if(event.dwDebugEventCode==CREATE_THREAD_DEBUG_EVENT) {
                auto& t=addThread(event.dwThreadId,event.u.CreateThread.hThread,reinterpret_cast<uint64_t>(event.u.CreateThread.lpStartAddress));
                if(!afterRelease || cleanupPhase=="final") freeze(t);tc=t.creation;
            } else if(event.dwDebugEventCode==EXIT_THREAD_DEBUG_EVENT) {
                auto it=threads.find(event.dwThreadId); if(it!=threads.end()) { tc=it->second->creation;markExited(*it->second,"debug_event",event.u.ExitThread.dwExitCode,true); }
            } else if(event.dwDebugEventCode==EXIT_PROCESS_DEBUG_EVENT) {
                targetExited=true;
            } else if(event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT) {
                auto it=threads.find(event.dwThreadId);
                if(it==threads.end()) throw Error("cleanup_exception_thread_unknown");
                auto& t=*it->second;tc=t.creation;
                if(threadCreated(t.handle)!=t.creation || GetProcessIdOfThread(t.handle)!=pid) throw Error("cleanup_exception_thread_identity");
                if(isInitialBreakpoint(t)) {
                    continuation=DBG_CONTINUE;initialBreakpointConsumed=true;classification="verified_initial_breakpoint";
                    log.add("ui_probe_initial_breakpoint_cancelled","\"thread_id\":"+std::to_string(t.id)+",\"thread_creation_filetime\":"+quote(std::to_string(t.creation))+
                        ",\"continue_status\":\"DBG_CONTINUE\",\"hardware_breakpoint_armed\":false");
                } else {
                    const auto c=context(t.handle);
                    exceptionEvidence=",\"observed_registers\":"+drJson(c)+",\"observed_rip\":"+quote(hex(c.Rip))+
                        ",\"observed_eflags\":"+quote(hex(c.EFlags));
                    if(isOwnedHit(t,c) && (c.Dr6&kMeaningfulDr6)==1 && !(c.EFlags&kTrapFlag)) {
                        CONTEXT expected=t.original;expected.Dr0=target;expected.Dr7|=1;expected.Dr6=c.Dr6;
                        if(!sameArmedDr(c,expected)) throw Error("cleanup_owned_debug_registers_changed");
                        if(!afterRelease && !t.frozen) throw Error("cleanup_owned_thread_not_frozen");
                        continuation=DBG_CONTINUE;own=true;classification="saved_armed_dr0_b0_exact_site_no_tf";
                    } else if(afterRelease && t.lateOwnProof && t.modified && t.disarmed && event.u.Exception.dwFirstChance &&
                              event.u.Exception.ExceptionRecord.ExceptionCode==EXCEPTION_SINGLE_STEP &&
                              reinterpret_cast<uint64_t>(event.u.Exception.ExceptionRecord.ExceptionAddress)==target && c.Rip==target &&
                              !(c.EFlags&kTrapFlag)) {
                        if((c.Dr0!=target && c.Dr0!=t.original.Dr0) || c.Dr1!=t.original.Dr1 || c.Dr2!=t.original.Dr2 || c.Dr3!=t.original.Dr3 ||
                           ((c.Dr7&~0x400ULL)!=(t.original.Dr7&~0x400ULL) && (c.Dr7&~0x400ULL)!=((t.original.Dr7|1)&~0x400ULL)) ||
                           ((c.Dr6&kMeaningfulDr6)!=0 && (c.Dr6&kMeaningfulDr6)!=1)) throw Error("cleanup_late_context_has_foreign_debug_state");
                        continuation=DBG_CONTINUE;own=true;classification="pre_disarm_dr0_b0_exact_site_pending_proof";
                    } else if(continuation==DBG_CONTINUE && t.modified && event.u.Exception.ExceptionRecord.ExceptionCode==EXCEPTION_SINGLE_STEP &&
                              reinterpret_cast<uint64_t>(event.u.Exception.ExceptionRecord.ExceptionAddress)==target && c.Rip==target) {
                        own=true;classification="already_validated_pending_owned_event";
                    } else {
                        continuation=DBG_EXCEPTION_NOT_HANDLED;classification="foreign_exception_forwarded";
                        if(event.u.Exception.ExceptionRecord.ExceptionCode==EXCEPTION_SINGLE_STEP &&
                           reinterpret_cast<uint64_t>(event.u.Exception.ExceptionRecord.ExceptionAddress)==target)
                            throw Error("cleanup_site_exception_ownership_unknown");
                        ++exceptionCount;
                    }
                    if(own) {
                        t.cleanupOwnConsumed=true;
                        if(afterRelease) {
                            // The late exception's own captured context is now
                            // available. Remove our DR from that context before
                            // ContinueDebugEvent can reapply it.
                            auto clean=c;clean.ContextFlags=CONTEXT_DEBUG_REGISTERS;
                            clean.Dr0=t.original.Dr0;clean.Dr1=t.original.Dr1;clean.Dr2=t.original.Dr2;clean.Dr3=t.original.Dr3;
                            clean.Dr6=t.original.Dr6;clean.Dr7=t.original.Dr7;
                            check(SetThreadContext(t.handle,&clean)!=0,"cleanup_late_context_clear_failed");
                            if(!sameDr(context(t.handle),t.original)) throw Error("cleanup_late_context_clear_unverified");
                            t.lateOwnProof=false;
                        }
                    }
                }
            }
            std::string details="\"drain_index\":"+std::to_string(drainedDebugEvents)+",\"event_code\":"+std::to_string(event.dwDebugEventCode)+
                ",\"thread_id\":"+std::to_string(event.dwThreadId)+",\"creation_filetime\":"+quote(std::to_string(tc))+
                ",\"consumed_own_exception\":"+std::string(own?"true":"false")+",\"classification\":"+quote(classification)+
                ",\"phase\":"+quote(cleanupPhase=="final"?"final":afterRelease?"released":"disarm")+
                ",\"continue_status\":"+quote(continuation==DBG_CONTINUE?"DBG_CONTINUE":"DBG_EXCEPTION_NOT_HANDLED");
            if(event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT) details+=",\"exception_code\":"+quote(hex(event.u.Exception.ExceptionRecord.ExceptionCode))+
                ",\"site\":"+quote(hex(reinterpret_cast<uint64_t>(event.u.Exception.ExceptionRecord.ExceptionAddress)))+
                ",\"first_chance\":"+std::string(event.u.Exception.dwFirstChance?"true":"false");
            continueEvent();
            log.add("ui_probe_cleanup_event",details+exceptionEvidence+",\"continue_verified\":true");
            if(targetExited) { debugEventsDrained=true;return; }
        }
    }
    void releaseFrozenThreads() {
        for(auto& p:threads) {
            auto& t=*p.second;if(!t.frozen) continue;
            if(t.exited) { ++frozenThreadsExited;t.frozen=false;continue; }
            const DWORD count=ResumeThread(t.handle);
            if(count==static_cast<DWORD>(-1)) {
                if(WaitForSingleObject(t.handle,0)!=WAIT_OBJECT_0) throw Error("cleanup_resume_failed",GetLastError());
                ++frozenThreadsExited;markExited(t,"held_handle_signaled");t.frozen=false;continue;
            }
            t.frozen=false;
            if(count!=t.suspendBefore+1) throw Error("suspend_count_changed_by_other_actor");
            ++resumedThreads;
            log.add("ui_probe_thread_resumed","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                ",\"phase\":"+quote(t.frozenPhase)+",\"prior_count\":"+std::to_string(count)+",\"expected_prior_count\":"+std::to_string(t.suspendBefore+1)+
                ",\"remaining_count\":"+std::to_string(t.suspendBefore)+",\"verified\":true");
        }
    }
    void cleanup() noexcept {
        if(!attached) return;
        try {
            if(targetExited || WaitForSingleObject(*process,0)==WAIT_OBJECT_0) {
                if(!initialBreakpointConsumed) cleanupIssue("initial_breakpoint_handshake_incomplete");
                if(pending) continueEvent(); targetExited=true; attached=false; detached=true;
                log.add("ui_probe_cleanup","\"target_exited\":true,\"restoration\":\"not_applicable_exited_process\",\"no_pid_reopen\":true"); return;
            }
            // Freeze with balanced private suspend increments, including threads
            // created during the timeout race. Never rewind another owner's count.
            for(auto& p:threads) freeze(*p.second);
            // Discovery is supplemental: a failure must not skip restoration
            // through the handles we already own, nor the remaining pass.
            for(unsigned pass=0;pass<2;++pass) {
                try { discoverForCleanup(); }
                catch(const Error& e) { cleanupIssue(e.what(),e.code); }
                catch(...) { cleanupIssue("unexpected_cleanup_discovery_exception"); }
            }
            // Keep private suspends and original armed context until every
            // queued exception is continued. Restoring DR first can resurrect
            // old exception contexts or forward a queued #DB after detach.
            try { drainBeforeRestore(); }
            catch(const Error& e) { cleanupIssue(e.what(),e.code);recoveryRequired=true;return; }
            catch(...) { cleanupIssue("unexpected_cleanup_drain_exception");recoveryRequired=true;return; }
            if(!initialBreakpointConsumed) cleanupIssue("initial_breakpoint_handshake_incomplete");
            for(auto& p:threads) {
                auto& t=*p.second;if(!t.modified || t.exited) continue;
                if(!t.frozen) throw Error("disarm_thread_not_frozen");
                auto c=context(t.handle);
                if(fixtureCleanupFault=="ambiguous-site" && !fixtureAmbiguousSiteFaultUsed) {
                    // Fixture-only fault injection, never a naturally observed
                    // exception or a runnable context. Containment is required.
                    fixtureAmbiguousSiteFaultUsed=true;
                    c.ContextFlags=CONTEXT_DEBUG_REGISTERS|CONTEXT_CONTROL;
                    c.Rip=target;c.Dr0=target;c.Dr7|=1;c.Dr6=0;c.EFlags&=~kTrapFlag;
                    check(SetThreadContext(t.handle,&c)!=0,"fixture_ambiguous_site_setup");
                    c=context(t.handle);
                    if(c.Rip!=target || c.Dr0!=target || !(c.Dr7&1) || (c.Dr6&kMeaningfulDr6)) throw Error("fixture_ambiguous_site_unverified");
                    log.add("ui_probe_fixture_fault","\"fault\":\"synthetic_exact_site_b0_clear\",\"thread_id\":"+std::to_string(t.id)+",\"not_executed\":true");
                }
                CONTEXT expected=t.original;expected.Dr0=target;expected.Dr7|=1;expected.Dr6=c.Dr6;
                t.lateOwnProof=!t.cleanupOwnConsumed && c.Rip==target && sameArmedDr(c,expected) &&
                    (c.Dr6&kMeaningfulDr6)==1 && !(c.EFlags&kTrapFlag);
                const bool ambiguousSite=!t.cleanupOwnConsumed && c.Rip==target && c.Dr0==target && (c.Dr7&1) && !t.lateOwnProof;
                const bool externalSuspend=t.suspendBefore!=0;
                if(ambiguousSite || externalSuspend) {
                    deliveryUncertain=true;
                    log.add("ui_probe_delivery_unverified","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                        ",\"exact_site_without_owned_exception_proof\":"+(ambiguousSite?"true":"false")+",\"external_suspend_count\":"+std::to_string(t.suspendBefore)+
                        ",\"registers\":"+drJson(c)+",\"rip\":"+quote(hex(c.Rip))+",\"eflags\":"+quote(hex(c.EFlags))+
                        ",\"cleanup_owned_exception_consumed\":"+(t.cleanupOwnConsumed?"true":"false")+",\"exception_delivery_verified\":false,\"requires_containment\":true");
                    if(ambiguousSite) fixtureWitness(L"_uncertain_site");
                    if(externalSuspend) fixtureWitness(L"_uncertain_suspend");
                }
                const auto before=c;
                c.ContextFlags=CONTEXT_DEBUG_REGISTERS;
                c.Dr0=t.original.Dr0;c.Dr1=t.original.Dr1;c.Dr2=t.original.Dr2;c.Dr3=t.original.Dr3;c.Dr6=t.original.Dr6;c.Dr7=t.original.Dr7;
                check(SetThreadContext(t.handle,&c)!=0,"disarm_context_failed");
                const auto actual=context(t.handle);if(!sameDr(actual,t.original)) throw Error("disarm_context_unverified");
                t.disarmed=true;
                log.add("ui_probe_thread_disarmed","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                    ",\"before_registers\":"+drJson(before)+",\"before_rip\":"+quote(hex(before.Rip))+",\"before_eflags\":"+quote(hex(before.EFlags))+
                    ",\"pending_own_site_proof\":"+std::string(t.lateOwnProof?"true":"false")+",\"registers\":"+drJson(actual)+",\"verified\":true");
            }
            disarmRegistersVerified=std::all_of(threads.begin(),threads.end(),[](const auto& p) {
                return !p.second->modified || p.second->exited || p.second->disarmed;
            });
            if(deliveryUncertain) {
                // Restored DR values do not disprove an already queued #DB.
                // Do not remove another owner's suspend, and do not detach.
                // Keep our private freezes until the same held target is
                // contained by the external guardian. This is not success.
                if(disarmRegistersVerified) fixtureWitness(L"_uncertain_dr_restored");
                cleanupIssue("exception_delivery_unverified");recoveryRequired=true;return;
            }
            // Suspended threads can still hide an exception that is not yet
            // available to WaitForDebugEvent. Let that delivery happen while
            // attached, with DR disabled, then process and clear its context.
            releaseFrozenThreads();
            drainBeforeRestore(true);
            cleanupPhase="final";
            for(auto& p:threads) freeze(*p.second);
            discoverForCleanup();
            drainBeforeRestore(true);
            for(auto& p:threads) {
                auto& t=*p.second; if(!t.modified || t.exited) continue;
                if(!t.frozen) { cleanupIssue("live_modified_thread_not_frozen"); continue; }
                try {
                    if(t.suspendBefore) {
                        deliveryUncertain=true;
                        log.add("ui_probe_delivery_unverified","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+
                            ",\"phase\":\"final\",\"external_suspend_count\":"+std::to_string(t.suspendBefore)+
                            ",\"exception_delivery_verified\":false,\"requires_containment\":true");
                        fixtureWitness(L"_uncertain_suspend");
                    }
                    if(fixtureCleanupFault=="final-restore" && !fixtureFinalRestoreFaultUsed) {
                        fixtureFinalRestoreFaultUsed=true;
                        auto fault=context(t.handle);fault.ContextFlags=CONTEXT_DEBUG_REGISTERS;fault.Dr0=target;fault.Dr7|=1;
                        check(SetThreadContext(t.handle,&fault)!=0,"fixture_reintroduce_dr_failed");
                        if(context(t.handle).Dr0!=target) throw Error("fixture_reintroduced_dr_unverified");
                        log.add("ui_probe_fixture_fault","\"fault\":\"final_restore_with_residual_own_dr\",\"thread_id\":"+std::to_string(t.id));
                        throw Error("fixture_final_restore_failed",ERROR_ACCESS_DENIED);
                    }
                    auto c=context(t.handle); c.ContextFlags=CONTEXT_DEBUG_REGISTERS;
                    c.Dr0=t.original.Dr0;c.Dr1=t.original.Dr1;c.Dr2=t.original.Dr2;c.Dr3=t.original.Dr3;c.Dr6=t.original.Dr6;c.Dr7=t.original.Dr7;
                    if(t.rfOwned && c.Rip==target) { c.ContextFlags|=CONTEXT_CONTROL; c.EFlags=(c.EFlags&~kResumeFlag)|t.priorRf; }
                    check(SetThreadContext(t.handle,&c)!=0,"restore_context_failed");
                    const auto actual=context(t.handle); if(!sameDr(actual,t.original)) throw Error("restore_verification_failed");
                    if((c.ContextFlags&CONTEXT_CONTROL)==CONTEXT_CONTROL && (actual.EFlags&kResumeFlag)!=(c.EFlags&kResumeFlag)) throw Error("resume_flag_restore_verification_failed");
                    ++restored; t.modified=false;
                    log.add("ui_probe_thread_restored","\"thread_id\":"+std::to_string(t.id)+",\"creation_filetime\":"+quote(std::to_string(t.creation))+",\"registers\":"+drJson(actual)+",\"verified\":true");
                } catch(const Error& e) { cleanupIssue(e.what(),e.code); }
                catch(...) { cleanupIssue("unexpected_thread_restore_exception"); }
            }
            // This guard must precede the FIRST detach. A successful detach
            // would otherwise make the fallback attached-check unreachable
            // while a live thread still carried unverified or residual DR.
            if(std::any_of(threads.begin(),threads.end(),[](const auto& p) { return p.second->modified && !p.second->exited; })) {
                cleanupIssue("live_modified_thread_restore_unverified");recoveryRequired=true;return;
            }
            if(deliveryUncertain) {
                fixtureWitness(L"_uncertain_dr_restored");
                cleanupIssue("exception_delivery_unverified");recoveryRequired=true;return;
            }
            if(WaitForDebugEventEx(&event,20)) {
                pending=true;continuation=event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT?DBG_EXCEPTION_NOT_HANDLED:DBG_CONTINUE;closeEventFile();
                cleanupIssue("cleanup_event_after_final_restore");recoveryRequired=true;return;
            }
            if(GetLastError()!=ERROR_SEM_TIMEOUT) { cleanupIssue("cleanup_final_queue_check_failed",GetLastError());recoveryRequired=true;return; }
            queueQuiescent=true;
            log.add("ui_probe_cleanup_queue_quiescent","\"phase\":\"final\",\"wait_ms\":20,\"debug_event_timeout\":true,\"resumed_delivery_complete\":true,\"delivery_scope\":\"debugger_visible_events_only\",\"all_threads_exception_delivery_verified\":false,\"final_freeze_held\":true");
            // With our suspend increments held, no instrumented thread can run
            // between the verified restore and detach.
            if(!DebugActiveProcessStop(pid)) cleanupIssue("detach_failed",GetLastError()); else { attached=false; detached=true; }
        } catch(const Error& e) { cleanupIssue(e.what(),e.code); } catch(...) { cleanupIssue("unexpected_cleanup_exception"); }
        if(attached && (!debugEventsDrained || !queueQuiescent ||
           std::any_of(threads.begin(),threads.end(),[](const auto& p) { return p.second->modified && !p.second->exited; }))) {
            recoveryRequired=true;return;
        }
        // Best effort continuation/detach after any individual restoration fault.
        // A failure is never upgraded to successful restoration.
        if(attached) {
            if(pending && ContinueDebugEvent(event.dwProcessId,event.dwThreadId,continuation)) pending=false;
            if(DebugActiveProcessStop(pid)) { attached=false; detached=true; }
            else cleanupIssue("fallback_detach_failed",GetLastError());
        }
        try { releaseFrozenThreads(); }
        catch(const Error& e) { cleanupIssue(e.what(),e.code); }
        catch(...) { cleanupIssue("unexpected_cleanup_release_error"); }
        suspendBalanceVerified=cleanupOk && resumedThreads+frozenThreadsExited==frozenThreads;
        try {
            const DWORD state=WaitForSingleObject(*process,0);
            if(!targetExited && state==WAIT_TIMEOUT) {
                BOOL d=TRUE; check(CheckRemoteDebuggerPresent(*process,&d)!=0,"post_detach_check"); if(d) throw Error("debugger_still_present");
                verifyIdentity(); verifyCode(); if(sha256(*file)!=expectedHash) throw Error("final_file_hash_mismatch");
            } else if(state==WAIT_OBJECT_0) targetExited=true;
            else if(state!=WAIT_TIMEOUT) cleanupIssue("post_cleanup_process_liveness_unknown",GetLastError());
        } catch(const Error& e) { cleanupIssue(e.what(),e.code); }
    }
    int run() {
        began=Clock::now();
        try {
            if(stopped(true)) {}
            else if(!awaitStart()) {}
            else {
                verifyIdentity(); verifyCode(); verifyAnchors();
                if(!preflightThreads() || stopped(true)) {}
                else {
                began=Clock::now(); // The observation budget starts at attach.
                attachWasAttempted=true;
                BOOL attachResult=FALSE; DWORD attachError=ERROR_ACCESS_DENIED;
                if(fixtureAttachFailure=="none") { attachResult=DebugActiveProcess(pid); attachError=GetLastError(); }
                else { log.add("ui_probe_fixture_fault","\"fault\":\"attach_return_false\",\"api_called\":false"); }
                if(!attachResult) { attachReturnedFalse=true; throw Error("debug_attach_denied",attachError); }
                attached=true; attachedOnce=true; attachmentEstablished=true;
                // Windows requires an established debug relationship first. This
                // unavoidable pre-FALSE window remains an external-guard risk.
                check(DebugSetProcessKillOnExit(FALSE)!=0,"kill_on_exit_false_failed");
                log.add("ui_probe_attached","\"kill_on_exit\":false,\"hardware_execute_breakpoint\":true,\"code_patched_by_helper\":false,"+limits());
                reason="timeout";
                while(true) {
                    if(stopped(false)) break;
                    if(log.rows.size()>=kLogLimit-2560) { reason="observation_record_limit"; break; }
                    const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-began).count();
                    if(elapsed>=maxMs) break;
                    if(!WaitForDebugEventEx(&event,static_cast<DWORD>(std::min<int64_t>(10,maxMs-elapsed)))) { if(GetLastError()==ERROR_SEM_TIMEOUT) continue; throw Error("wait_debug_event_failed",GetLastError()); }
                    pending=true;
                    continuation=event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT?DBG_EXCEPTION_NOT_HANDLED:DBG_CONTINUE;
                    if(++events>kEventLimit) throw Error("debug_event_limit");
                    // Deterministic own-fixture cancellation at the same pending
                    // attach event that cleanup may receive during a cancel race.
                    if(fixtureCancelAtInitial) {
                        auto t=threads.find(event.dwThreadId);
                        if(t!=threads.end() && isInitialBreakpoint(*t->second)) { reason="cancelled"; break; }
                    }
                    if(fixtureCancelAtOwnedHit && event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT) {
                        auto t=threads.find(event.dwThreadId);
                        if(t!=threads.end() && isOwnedHit(*t->second,context(t->second->handle))) { reason="cancelled"; break; }
                    }
                    if(fixtureCancelAtForeignException && initial && event.dwDebugEventCode==EXCEPTION_DEBUG_EVENT &&
                       (event.u.Exception.ExceptionRecord.ExceptionCode==0xe0424242 ||
                        reinterpret_cast<uint64_t>(event.u.Exception.ExceptionRecord.ExceptionAddress)!=target)) {
                        reason="cancelled";break;
                    }
                    handleEvent();
                    if(lifetimeInvalidated) break;
                    if(deadlineReached) { reason="timeout"; break; }
                    if(hits>=maxHits) { reason="hit_limit"; break; }
                    if(rejectedHits>=256) { reason="rejected_hit_limit"; break; }
                    if(targetExited) { continueEvent(); break; }
                    continueEvent(); if(initial) check(SetEvent(*armed)!=0,"armed_event_signal_failed");
                }
                }
            }
        } catch(const Error& e) {
            reason=e.what(); log.add("ui_probe_error","\"reason\":"+quote(reason)+",\"win32\":"+std::to_string(e.code));
            if(lifetimeProfile && !lifetimeInvalidated) {
                lifetimeInvalidated=true;
                log.add("ui_lifetime_invalidated","\"reason\":"+quote(reason)+",\"ui_profile\":"+quote(uiProfile)+",\"event_source\":\"observation_boundary_failure\",\"fixture_address_translation\":"+(lifetimeFixture?"true":"false")+",\"caller_invalidate_tracked_bindings_required\":true,\"candidate\":null,\"raw_dependencies\":[],\"restoration_status\":\"pending_cleanup\","+limits());
            }
        }
        cleanup();
        if(lifetimeProfile && !cleanupOk && !lifetimeInvalidated) {
            lifetimeInvalidated=true;
            log.add("ui_lifetime_invalidated","\"reason\":\"cleanup_unverified\",\"ui_profile\":"+quote(uiProfile)+",\"event_source\":\"cleanup_boundary_failure\",\"fixture_address_translation\":"+(lifetimeFixture?"true":"false")+",\"caller_invalidate_tracked_bindings_required\":true,\"candidate\":null,\"raw_dependencies\":[],\"restoration_status\":\"unverified\","+limits());
        }
        // A failed drain must never become detach-with-pending-exceptions.
        // The external holders terminate the same owned target first, then the
        // helper. No completed success output is emitted while this is held.
        if(recoveryRequired) {
            if(!ownedGame) {
                const auto name=L"Local\\EliteUiProbe_"+std::wstring(expectedNonce.begin(),expectedNonce.begin()+32)+L"_recovery";
                Handle witness(OpenEventW(EVENT_MODIFY_STATE,FALSE,name.c_str()));
                if(witness.h) SetEvent(witness);
            }
            for(;;) if(WaitForSingleObject(*process,100)==WAIT_OBJECT_0) { targetExited=true;break; }
        }
        if(attachReturnedFalse && !attachedOnce && !drModificationAttempted) {
            try {
                if(fixtureAttachFailure=="returned-false-query-failed") throw Error("fixture_post_failed_attach_query_failed");
                verifyIdentity(); BOOL debugger=TRUE;
                check(CheckRemoteDebuggerPresent(*process,&debugger)!=0,"failed_attach_debugger_check");
                failedAttachNoDebugger=debugger==FALSE;
                log.add("ui_probe_failed_attach_check","\"same_held_target_identity_verified\":true,\"debugger_present\":"+std::string(debugger?"true":"false"));
            } catch(const Error& e) { log.add("ui_probe_failed_attach_check","\"verified\":false,\"reason\":"+quote(e.what())); }
        }
        const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now()-began).count();
        const bool normal=reason=="timeout"||reason=="hit_limit"||reason=="cancelled"||reason=="cancelled_before_attach"||reason=="target_exited"||
            reason=="owner_ended"||reason=="owner_ended_before_attach"||reason=="start_timeout"||reason=="rejected_hit_limit";
        const bool observationSuccess=normal && cleanupOk && hits>0 && !targetExited && reason!="cancelled" && reason!="owner_ended" && !lifetimeInvalidated;
        log.add("ui_probe_finished","\"reason\":"+quote(reason)+",\"hits\":"+std::to_string(hits)+",\"rejected_hits\":"+std::to_string(rejectedHits)+",\"events\":"+std::to_string(events)+",\"forwarded_exceptions\":"+std::to_string(exceptionCount)+",\"elapsed_ms\":"+std::to_string(elapsed)+",\"restored_threads\":"+std::to_string(restored)+",\"modified_threads_exited\":"+std::to_string(exitedModified)+",\"cleanup_verified\":"+std::string(cleanupOk?"true":"false")+",\"detached\":"+std::string(detached?"true":"false")+",\"target_exited\":"+std::string(targetExited?"true":"false")+
            ",\"attached_once\":"+std::string(attachedOnce?"true":"false")+",\"dr_modification_attempted\":"+std::string(drModificationAttempted?"true":"false")+
            ",\"thread_preflight_attempted\":"+std::string(threadPreflightStarted?"true":"false")+
            ",\"dr_modified_once\":"+std::string(drModifiedOnce?"true":"false")+",\"no_attach_verified\":"+std::string((!attachWasAttempted||failedAttachNoDebugger)&&!attachedOnce&&!drModificationAttempted?"true":"false")+
            ",\"attach_returned_false\":"+std::string(attachReturnedFalse?"true":"false")+",\"failed_attach_no_debugger_verified\":"+std::string(failedAttachNoDebugger?"true":"false")+
            ",\"observation_success\":"+std::string(observationSuccess?"true":"false")+",\"restoration_verified\":"+std::string(attachedOnce&&cleanupOk&&detached&&!targetExited?"true":"false")+
            ",\"cleanup_debug_events_drained\":"+std::string(debugEventsDrained?"true":"false")+",\"cleanup_queue_quiescent\":"+std::string(queueQuiescent?"true":"false")+
            ",\"drained_debug_events\":"+std::to_string(drainedDebugEvents)+",\"suspend_balance_verified\":"+std::string(suspendBalanceVerified?"true":"false")+
            ",\"frozen_threads\":"+std::to_string(frozenThreads)+",\"resumed_threads\":"+std::to_string(resumedThreads)+",\"frozen_threads_exited\":"+std::to_string(frozenThreadsExited)+
            ",\"recovery_required\":"+std::string(recoveryRequired?"true":"false")+
            ",\"disarm_registers_verified\":"+(disarmRegistersVerified?"true":"false")+",\"exception_delivery_uncertain\":"+(deliveryUncertain?"true":"false")+
            ",\"exception_delivery_scope\":\"debugger_visible_events_only\",\"all_threads_exception_delivery_verified\":false"+
            ",\"restoration_scope\":\"recorded_frozen_context_readback_and_detach_only\",\"post_detach_thread_context_verified\":false,\"exception_context_reapplication_excluded\":false"+
            ",\"ui_profile\":"+quote(uiProfile)+",\"fixture_address_translation\":"+(lifetimeFixture?"true":"false")+
            ",\"invalidated_samples\":"+std::to_string(lifetimeInvalidated?1:0)+",\"caller_invalidate_tracked_bindings_required\":"+(lifetimeInvalidated?"true":"false")+
            ",\"continuous_coverage_verified\":false,\"caller_continuity_gap_on_completion\":"+(lifetimeProfile?"true":"false")+
            ",\"hard_realtime_bound\":false,\"abrupt_helper_exit_recovery\":\"external_guard_required\","+limits());
        log.flush(); return normal && cleanupOk?0:2;
    }
};

int gameFileGate(Args& a) {
    auto path=a.take(L"--expected-path"); a.finished(); auto requested=canonicalInput(path);
    Handle file(CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)); check(file.h!=INVALID_HANDLE_VALUE,"game_file_open");
    if(canonical(file)!=requested) throw Error("game_file_noncanonical");
    const auto digest=sha256(file); if(digest!=kGameHash) throw Error("game_build_changed");
    const auto expected=unhex(kGameGate); const auto bytes=fileCode(file,kGameSite-6,expected.size()); if(bytes!=expected) throw Error("game_candidate_code_changed");
    emit("ui_game_static_gate","\"sha256\":"+quote(digest)+",\"target_rva\":"+quote(hex(kGameSite))+",\"gate_rva\":"+quote(hex(kGameSite-6))+",\"code_hex\":"+quote(bytesHex(bytes.data(),bytes.size()))+",\"scope\":\"static_disk_only\",\"static_verified\":true,\"game_connected\":false,\"game_attach_blocked\":true,\"reason\":\"abrupt_exit_recovery_and_runner_stop_not_integrated\","+kLimits,stamp(),"system");
    return 0;
}
} // namespace

extern "C" __declspec(noinline) void FixtureMovieAdvance(void*) { ++fixtureMovie.calls; }

int wmain(int argc,wchar_t** argv) {
    SetErrorMode(SEM_FAILCRITICALERRORS|SEM_NOGPFAULTERRORBOX|SEM_NOOPENFILEERRORBOX);
    try {
        if(argc<2) throw Error("mode_required");
        const std::wstring mode=argv[1];
        outputMode=mode==L"--probe-owned-game"?"owned_game":mode==L"--probe-fixture"?"fixture":"other";
        outputSource=mode==L"--probe-owned-game"?"native":"fixture";
        if(mode==L"--fixture") { if(argc!=2) throw Error("fixture_arguments_not_allowed"); return fixture(); }
#ifdef ELITE_UI_LIFETIME_FIXTURE
        if(mode==L"--fixture-lifetime") { if(argc!=4||std::wstring(argv[2])!=L"--profile")throw Error("lifetime_fixture_arguments");return lifetimeFixture(utf8(argv[3])); }
#endif
        if(mode==L"--probe-game") throw Error("live_game_attach_blocked_abrupt_exit_recovery_and_runner_stop_unimplemented");
        Args args(argc,argv);
        if(mode==L"--verify-game-file") return gameFileGate(args);
        if(mode==L"--probe-owned-game") { Probe probe(args,true); return probe.run(); }
        if(mode!=L"--probe-fixture") throw Error("unknown_mode");
        Probe probe(args); return probe.run();
    } catch(const Error& e) {
        emit("ui_probe_rejected","\"reason\":"+quote(e.what())+",\"win32\":"+std::to_string(e.code)+","+runIdentity()+rejectionState()+","+kLimits,stamp(),outputSource); return 2;
    } catch(const std::exception& e) {
        emit("ui_probe_rejected","\"reason\":"+quote(e.what())+","+runIdentity()+rejectionState()+","+kLimits,stamp(),outputSource); return 2;
    }
}
