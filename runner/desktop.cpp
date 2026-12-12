#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <oleauto.h>
#include <UIAutomation.h>
#include <wrl/client.h>
#include <string>
#include <sstream>
#include <iostream>
#include <vector>
#include <stdexcept>
#include <cmath>
#include <cwctype>

using Microsoft::WRL::ComPtr;
static std::string utf8(const std::wstring& text) {
    if (text.empty()) return {};
    int size = WideCharToMultiByte(CP_UTF8, 0, text.c_str(), static_cast<int>(text.size()), nullptr, 0, nullptr, nullptr);
    std::string result(size, '\0');
    WideCharToMultiByte(CP_UTF8, 0, text.c_str(), static_cast<int>(text.size()), result.data(), size, nullptr, nullptr);
    return result;
}
static std::string quote(const std::wstring& text) {
    std::string result = "\"";
    for (unsigned char c : utf8(text)) {
        if (c == '\\' || c == '"') { result += '\\'; result += c; }
        else if (c == '\n') result += "\\n";
        else if (c == '\r') result += "\\r";
        else if (c == '\t') result += "\\t";
        else if (c >= 32) result += c;
    }
    return result + "\"";
}
static void check(HRESULT result, const char* message) { if (FAILED(result)) throw std::runtime_error(message); }
struct TargetWindows { DWORD pid; std::vector<HWND> values; };
static BOOL CALLBACK enumerate(HWND window, LPARAM param) {
    auto& target = *reinterpret_cast<TargetWindows*>(param);
    DWORD pid = 0; GetWindowThreadProcessId(window, &pid);
    if (pid == target.pid && IsWindowVisible(window) && GetWindow(window, GW_OWNER) == nullptr) target.values.push_back(window);
    return TRUE;
}
static TargetWindows visiblePrimaryWindows(DWORD pid) {
    TargetWindows target{pid, {}};
    if (!EnumWindows(enumerate, reinterpret_cast<LPARAM>(&target))) {
        throw std::runtime_error("primary window enumeration failed");
    }
    return target;
}
static void identity(DWORD pid, ULONGLONG expectedTime, const std::wstring& expectedPath) {
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!process) throw std::runtime_error("process is not queryable");
    FILETIME start{}, end{}, kernel{}, user{};
    wchar_t path[32768]{}; DWORD count = 32768;
    bool good = GetProcessTimes(process, &start, &end, &kernel, &user) && QueryFullProcessImageNameW(process, 0, path, &count);
    ULONGLONG actual = (static_cast<ULONGLONG>(start.dwHighDateTime) << 32) | start.dwLowDateTime;
    CloseHandle(process);
    if (!good || actual != expectedTime || _wcsicmp(path, expectedPath.c_str())) throw std::runtime_error("process identity changed");
}
static void windowIdentity(HWND window, DWORD pid, ULONGLONG creation, const std::wstring& path) {
    identity(pid, creation, path);
    DWORD owner = 0;
    GetWindowThreadProcessId(window, &owner);
    if (!IsWindow(window) || owner != pid) throw std::runtime_error("window identity changed");
    auto current = visiblePrimaryWindows(pid);
    if (current.values.size() != 1 || current.values[0] != window) throw std::runtime_error("primary window identity changed");
}
static ComPtr<IUIAutomationElement> optionalById(IUIAutomation* automation, IUIAutomationElement* root,
                                               const wchar_t* id, TreeScope scope = TreeScope_Descendants) {
    VARIANT value; VariantInit(&value); value.vt = VT_BSTR; value.bstrVal = SysAllocString(id);
    ComPtr<IUIAutomationCondition> condition;
    HRESULT created = automation->CreatePropertyCondition(UIA_AutomationIdPropertyId, value, &condition);
    VariantClear(&value); check(created, "UIA condition failed");
    ComPtr<IUIAutomationElementArray> matches;
    check(root->FindAll(scope, condition.Get(), &matches), "UIA lookup failed");
    int count = 0; check(matches->get_Length(&count), "UIA count failed");
    if (count > 1) throw std::runtime_error("UIA control is not unique");
    if (count == 0) return {};
    ComPtr<IUIAutomationElement> result; check(matches->GetElement(0, &result), "UIA element missing");
    return result;
}
static std::wstring nameOf(IUIAutomationElement* element) {
    BSTR label = nullptr; check(element->get_CurrentName(&label), "UIA name missing");
    std::wstring result(label ? label : L""); SysFreeString(label); return result;
}
static constexpr wchar_t linkedStoreId[] = L"PART_LinkedToAStoreTitle";
static constexpr wchar_t storeLoginId[] = L"PART_LogInWithStore";
static bool currentVisibleElement(IUIAutomationElement* element, CONTROLTYPEID expectedType,
                                  DWORD pid, bool requireEnabled) {
    if (!element) return false;
    CONTROLTYPEID actualType = 0;
    int owner = 0;
    BOOL offscreen = TRUE;
    if (FAILED(element->get_CurrentControlType(&actualType)) || actualType != expectedType ||
        FAILED(element->get_CurrentProcessId(&owner)) || static_cast<DWORD>(owner) != pid ||
        FAILED(element->get_CurrentIsOffscreen(&offscreen)) || offscreen) return false;
    if (!requireEnabled) return true;
    BOOL enabled = FALSE;
    return SUCCEEDED(element->get_CurrentIsEnabled(&enabled)) && enabled;
}
static bool sameElement(IUIAutomation* automation, IUIAutomationElement* expected,
                        IUIAutomationElement* current) {
    BOOL same = FALSE;
    return expected && current && SUCCEEDED(automation->CompareElements(expected, current, &same)) && same;
}
static ComPtr<IUIAutomationInvokePattern> linkedSteamConfirmation(
    IUIAutomation* automation, IUIAutomationElement* root, IUIAutomationElement* marker,
    IUIAutomationElement* button, DWORD pid) {
    if (!marker || !button) return {};
    auto frame = optionalById(automation, root, L"MainFrame");
    if (!currentVisibleElement(frame.Get(), UIA_PaneControlTypeId, pid, true)) return {};
    auto frameMarker = optionalById(automation, frame.Get(), linkedStoreId, TreeScope_Children);
    auto frameButton = optionalById(automation, frame.Get(), storeLoginId, TreeScope_Children);
    if (!sameElement(automation, marker, frameMarker.Get()) ||
        !sameElement(automation, button, frameButton.Get()) ||
        !currentVisibleElement(marker, UIA_TextControlTypeId, pid, false) ||
        !currentVisibleElement(button, UIA_ButtonControlTypeId, pid, true) ||
        nameOf(marker) != L"this steam account is linked to a frontier account:" ||
        nameOf(button) != L"log in with steam") return {};
    ComPtr<IUIAutomationInvokePattern> invoke;
    if (FAILED(button->GetCurrentPatternAs(UIA_InvokePatternId, IID_PPV_ARGS(&invoke)))) return {};
    return invoke;
}
static bool equalsIgnoreCase(const std::wstring& a, const std::wstring& b) {
    return CompareStringOrdinal(a.c_str(), static_cast<int>(a.size()), b.c_str(), static_cast<int>(b.size()), TRUE) == CSTR_EQUAL;
}
static std::wstring extractPrettyProductName(const std::wstring& expectedProduct) {
    size_t paren = expectedProduct.rfind(L" (");
    if (paren != std::wstring::npos && paren > 0 && expectedProduct.back() == L')') {
        return expectedProduct.substr(0, paren);
    }
    return expectedProduct;
}
static void invokeElement(IUIAutomationElement* element, const char* errMsg) {
    ComPtr<IUIAutomationInvokePattern> invoke;
    check(element->GetCurrentPatternAs(UIA_InvokePatternId, IID_PPV_ARGS(&invoke)), errMsg);
    check(invoke->Invoke(), errMsg);
}
static void clickScreenPointInWindow(HWND window, int screenX, int screenY, bool useSendInput, bool restorePreviousForeground = true) {
    if (!useSendInput) {
        POINT pt{screenX, screenY};
        if (!ScreenToClient(window, &pt)) throw std::runtime_error("ScreenToClient failed");
        LPARAM lp = MAKELPARAM(pt.x, pt.y);
        PostMessageW(window, WM_MOUSEMOVE, 0, lp);
        Sleep(15);
        if (!PostMessageW(window, WM_LBUTTONDOWN, MK_LBUTTON, lp)) throw std::runtime_error("WM_LBUTTONDOWN failed");
        Sleep(35);
        if (!PostMessageW(window, WM_LBUTTONUP, 0, lp)) throw std::runtime_error("WM_LBUTTONUP failed");
        return;
    }
    HWND prevFg = GetForegroundWindow();
    if (IsIconic(window)) ShowWindow(window, SW_RESTORE);
    SetForegroundWindow(window);
    Sleep(50);
    POINT saved{};
    bool hasSaved = GetCursorPos(&saved) != FALSE;
    SetCursorPos(screenX, screenY);
    Sleep(25);
    INPUT inputs[2]{};
    inputs[0].type = INPUT_MOUSE;
    inputs[0].mi.dwFlags = MOUSEEVENTF_LEFTDOWN;
    inputs[1].type = INPUT_MOUSE;
    inputs[1].mi.dwFlags = MOUSEEVENTF_LEFTUP;
    UINT sent = SendInput(2, inputs, sizeof(INPUT));
    Sleep(25);
    if (hasSaved) SetCursorPos(saved.x, saved.y);
    if (restorePreviousForeground && prevFg && prevFg != window && IsWindow(prevFg)) {
        SetForegroundWindow(prevFg);
    }
    if (sent != 2) throw std::runtime_error("SendInput mouse click failed");
}
static std::wstring trimWhitespace(const std::wstring& s);

#include "launcher_uia.hpp"
#include "launcher_watch.hpp"

static std::wstring trimWhitespace(const std::wstring& s) {
    size_t start = 0;
    while (start < s.size() && iswspace(s[start])) ++start;
    size_t end = s.size();
    while (end > start && iswspace(s[end - 1])) --end;
    return s.substr(start, end - start);
}
static bool findUniqueProductCardCenter(IUIAutomation* automation, IUIAutomationElement* productList,
                                        const std::wstring& prettyName, DWORD pid, HWND window,
                                        int& outScreenX, int& outScreenY) {
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_TextControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    HRESULT hr = automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond);
    VariantClear(&vt);
    if (FAILED(hr)) return false;
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(productList->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return false;
    int len = 0;
    if (FAILED(items->get_Length(&len))) return false;
    RECT winRect{};
    if (!GetWindowRect(window, &winRect)) return false;
    std::vector<POINT> cards;
    for (int i = 0; i < len; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el) continue;
        if (!currentVisibleElement(el.Get(), UIA_TextControlTypeId, pid, false)) continue;
        std::wstring label;
        try { label = trimWhitespace(nameOf(el.Get())); } catch (...) { continue; }
        if (!equalsIgnoreCase(label, prettyName)) continue;
        RECT rc{};
        if (FAILED(el->get_CurrentBoundingRectangle(&rc))) continue;
        if (rc.right <= rc.left || rc.bottom <= rc.top) continue;
        int tx = (rc.left + rc.right) / 2;
        int ty = (rc.top + rc.bottom) / 2;
        if (tx < winRect.left || tx > winRect.right || ty < winRect.top || ty > winRect.bottom) continue;
        // WPF Label exposes both Label and inner AccessText as nested UIA_TextControlTypeId
        // elements at the same card coordinates; collapse overlapping hits on the same card.
        bool sameCard = false;
        for (const auto& existing : cards) {
            if (std::abs(existing.x - tx) <= 40 && std::abs(existing.y - ty) <= 40) {
                sameCard = true;
                break;
            }
        }
        if (!sameCard) cards.push_back(POINT{tx, ty});
    }
    if (cards.size() != 1) return false;
    outScreenX = cards[0].x;
    outScreenY = cards[0].y;
    return true;
}

int wmain(int argc, wchar_t** argv) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (argc < 5 || argc > 7) { std::cerr << "usage: desktop-helper inspect|launcher-state|watch-launcher|launcher-action|play|focus|close|confirm-steam|select-product PID CREATION_FILETIME EXE_PATH [ARG1] [ARG2]\n"; return 2; }
    try {
        std::wstring action = argv[1]; DWORD pid = std::stoul(argv[2]); ULONGLONG creation = std::stoull(argv[3]);
        identity(pid, creation, argv[4]);
        auto windows = visiblePrimaryWindows(pid);
        if (action == L"inspect" && windows.values.empty()) {
            identity(pid, creation, argv[4]);
            auto current = visiblePrimaryWindows(pid);
            if (current.values.empty()) {
                std::cout << "{\"kind\":\"launcher_initializing\",\"reason\":\"no_visible_primary_window\"}\n"; return 0;
            }
            windows.values = current.values;
        }
        if (windows.values.size() != 1) throw std::runtime_error("target must have exactly one visible primary window");
        HWND window = windows.values[0];
        if (action == L"focus") {
            windowIdentity(window, pid, creation, argv[4]);
            if (IsIconic(window)) ShowWindow(window, SW_RESTORE);
            if (!SetForegroundWindow(window)) throw std::runtime_error("foreground focus was not granted");
            std::cout << "{\"action\":\"focus\",\"requested\":true}\n"; return 0;
        }
        if (action == L"close") {
            windowIdentity(window, pid, creation, argv[4]);
            if (!PostMessageW(window, WM_CLOSE, 0, 0)) throw std::runtime_error("close request failed");
            std::cout << "{\"action\":\"close\",\"requested\":true,\"exit_verified\":false}\n"; return 0;
        }
        if (action != L"inspect" && action != L"launcher-state" && action != L"watch-launcher" && action != L"launcher-action" && action != L"play" && action != L"confirm-steam" && action != L"select-product") throw std::runtime_error("unknown action");
        if (action == L"confirm-steam" || action == L"select-product" || action == L"launcher-state" || action == L"watch-launcher" || action == L"launcher-action") {
            std::wstring path = argv[4];
            const auto separator = path.find_last_of(L"\\/");
            bool expectedArgOk = (action == L"confirm-steam" || action == L"launcher-state" || action == L"watch-launcher")
                ? (argc == 5)
                : (action == L"launcher-action")
                    ? ((argc == 6 || argc == 7) && argv[5][0] != L'\0')
                    : (argc == 6 && argv[5][0] != L'\0');
            if (!expectedArgOk || separator == std::wstring::npos ||
                _wcsicmp(path.c_str() + separator + 1, L"EDLaunch.exe")) {
                throw std::runtime_error("launcher action target or arguments are invalid");
            }
        }
        check(CoInitializeEx(nullptr, COINIT_MULTITHREADED), "COM initialization failed");
        struct Cleanup { ~Cleanup() { CoUninitialize(); } } cleanup;
        ComPtr<IUIAutomation> automation;
        check(CoCreateInstance(CLSID_CUIAutomation, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&automation)), "UIA creation failed");
        ComPtr<IUIAutomationElement> root;
        check(automation->ElementFromHandle(window, &root), "window UIA missing");
        if (action == L"launcher-state") {
            windowIdentity(window, pid, creation, argv[4]);
            emitLauncherStateJson(automation.Get(), root.Get(), pid);
            return 0;
        }
        if (action == L"watch-launcher") {
            windowIdentity(window, pid, creation, argv[4]);
            return runLauncherWatchLoop(automation.Get(), root.Get(), window, pid, creation, argv[4]);
        }
        if (action == L"launcher-action") {
            std::wstring subAction = argv[5];
            std::wstring subArg = (argc == 7) ? argv[6] : L"";
            return handleLauncherAction(automation.Get(), root.Get(), window, pid, creation, argv[4], subAction, subArg);
        }
        auto play = optionalById(automation.Get(), root.Get(), L"PART_BigBtn");
        auto productElement = optionalById(automation.Get(), root.Get(), L"PART_ProjectName");
        auto login = optionalById(automation.Get(), root.Get(), L"PART_LogInBtn");
        auto linkedStore = optionalById(automation.Get(), root.Get(), linkedStoreId);
        auto storeLogin = optionalById(automation.Get(), root.Get(), storeLoginId);
        if (login && play) throw std::runtime_error("launcher login and Play states are ambiguous");
        if (linkedStore || storeLogin) {
            if (login || play) throw std::runtime_error("linked Steam and other launcher states are ambiguous");
            if (action == L"play") throw std::runtime_error("launcher login is required; no operation was invoked");
            auto invoke = linkedSteamConfirmation(automation.Get(), root.Get(), linkedStore.Get(), storeLogin.Get(), pid);
            windowIdentity(window, pid, creation, argv[4]);
            if (!IsWindowEnabled(window)) invoke.Reset();
            if (action == L"inspect") {
                if (invoke) {
                    std::cout << "{\"kind\":\"launcher_login_required\",\"button\":\"log in with steam\",\"enabled\":true,\"steam_linked_confirmation\":true}\n";
                } else {
                    std::cout << "{\"kind\":\"launcher_login_required\",\"button\":\"\",\"enabled\":false,\"steam_linked_confirmation\":false}\n";
                }
                return 0;
            }
            if (!invoke) throw std::runtime_error("linked Steam confirmation is not available");
            check(invoke->Invoke(), "linked Steam confirmation request failed");
            std::cout << "{\"kind\":\"launcher_steam_confirmation_requested\",\"requested\":true}\n";
            return 0;
        }
        if (action == L"confirm-steam") throw std::runtime_error("linked Steam confirmation is not available");
        if (login) {
            if (action != L"inspect") throw std::runtime_error("launcher login is required; no operation was invoked");
            // Read only the exact login button, never credential fields or values.
            std::wstring loginName = nameOf(login.Get()); BOOL loginEnabled = FALSE;
            check(login->get_CurrentIsEnabled(&loginEnabled), "login enabled state missing");
            windowIdentity(window, pid, creation, argv[4]);
            std::cout << "{\"kind\":\"launcher_login_required\",\"button\":" << quote(loginName)
                      << ",\"enabled\":" << (loginEnabled ? "true" : "false") << "}\n"; return 0;
        }
        if (action == L"select-product") {
            std::wstring expectedProduct = argv[5];
            std::wstring prettyName = extractPrettyProductName(expectedProduct);
            auto matchesExpectedProduct = [&](const std::wstring& actual) -> bool {
                return equalsIgnoreCase(actual, expectedProduct) ||
                       equalsIgnoreCase(extractPrettyProductName(actual), prettyName);
            };
            if (productElement && play && matchesExpectedProduct(nameOf(productElement.Get()))) {
                std::wstring product = nameOf(productElement.Get());
                std::wstring name = nameOf(play.Get()); BOOL enabled = FALSE;
                check(play->get_CurrentIsEnabled(&enabled), "Play enabled state missing");
                windowIdentity(window, pid, creation, argv[4]);
                std::cout << "{\"kind\":\"launcher\",\"product\":" << quote(product)
                          << ",\"button\":" << quote(name)
                          << ",\"enabled\":" << (enabled ? "true" : "false")
                          << ",\"selected\":true,\"already_selected\":true}\n";
                return 0;
            }
            bool onVersionsPage = isLauncherVersionsPage(automation.Get(), root.Get(), pid, true);
            if (!onVersionsPage) {
                returnLauncherToFront(automation.Get(), root.Get(), window, pid, creation, argv[4]);
                auto smallBtn = optionalById(automation.Get(), root.Get(), L"PART_SmallBtn");
                if (!currentVisibleElement(smallBtn.Get(), UIA_ButtonControlTypeId, pid, true) ||
                    !isAllowlistedVersionsButtonLabel(trimWhitespace(nameOf(smallBtn.Get())))) {
                    throw std::runtime_error("VERSIONS button is not available");
                }
                windowIdentity(window, pid, creation, argv[4]);
                invokeElement(smallBtn.Get(), "VERSIONS button InvokePattern failed");
                for (int attempt = 0; attempt < 40; ++attempt) {
                    Sleep(100);
                    windowIdentity(window, pid, creation, argv[4]);
                    if (isLauncherVersionsPage(automation.Get(), root.Get(), pid, true)) {
                        onVersionsPage = true;
                        break;
                    }
                }
                if (!onVersionsPage) throw std::runtime_error("Versions page did not appear");
            }
            auto waitSelected = [&](int maxPolls) -> bool {
                for (int i = 0; i < maxPolls; ++i) {
                    Sleep(150);
                    windowIdentity(window, pid, creation, argv[4]);
                    auto pEl = optionalById(automation.Get(), root.Get(), L"PART_ProjectName");
                    auto bEl = optionalById(automation.Get(), root.Get(), L"PART_BigBtn");
                    auto bkEl = findLauncherBackButton(automation.Get(), root.Get(), pid, false);
                    if (!bkEl && pEl && isOnscreenElement(bEl.Get()) && matchesExpectedProduct(nameOf(pEl.Get()))) {
                        // Wait briefly if EDLaunch.exe transiently disables PART_BigBtn right after switching.
                        for (int readyPoll = 0; readyPoll < 12 && !isEnabledElement(bEl.Get()); ++readyPoll) {
                            Sleep(150);
                            windowIdentity(window, pid, creation, argv[4]);
                            bEl = optionalById(automation.Get(), root.Get(), L"PART_BigBtn");
                            if (!isOnscreenElement(bEl.Get())) break;
                        }
                        return true;
                    }
                }
                return false;
            };
            bool switched = false;
            for (int pass = 0; pass < 2 && !switched; ++pass) {
                int cx = 0, cy = 0;
                if (!findUniqueProductCardCenter(automation.Get(), root.Get(), prettyName, pid, window, cx, cy)) {
                    break;
                }
                windowIdentity(window, pid, creation, argv[4]);
                clickScreenPointInWindow(window, cx, cy, pass == 1);
                switched = waitSelected(pass == 0 ? 8 : 20);
                if (!switched) {
                    if (!isLauncherVersionsPage(automation.Get(), root.Get(), pid, false)) {
                        auto pEl = optionalById(automation.Get(), root.Get(), L"PART_ProjectName");
                        if (pEl && matchesExpectedProduct(nameOf(pEl.Get()))) switched = true;
                        break;
                    }
                }
            }
            if (!switched) {
                auto curBack = findLauncherBackButton(automation.Get(), root.Get(), pid, true);
                if (curBack) {
                    try { invokeElement(curBack.Get(), "Back invoke failed"); } catch (...) {}
                }
                throw std::runtime_error("could not select requested product in launcher");
            }
            auto finalProdEl = optionalById(automation.Get(), root.Get(), L"PART_ProjectName");
            auto finalPlay = optionalById(automation.Get(), root.Get(), L"PART_BigBtn");
            if (!finalProdEl || !finalPlay) throw std::runtime_error("launcher main controls missing after version switch");
            std::wstring finalProd = nameOf(finalProdEl.Get());
            std::wstring finalBtn = nameOf(finalPlay.Get()); BOOL finalEn = FALSE;
            check(finalPlay->get_CurrentIsEnabled(&finalEn), "Play enabled state missing");
            windowIdentity(window, pid, creation, argv[4]);
            std::cout << "{\"kind\":\"launcher\",\"product\":" << quote(finalProd)
                      << ",\"button\":" << quote(finalBtn)
                      << ",\"enabled\":" << (finalEn ? "true" : "false")
                      << ",\"selected\":true,\"already_selected\":false}\n";
            return 0;
        }
        if (!play || !productElement) {
            if (action != L"inspect") throw std::runtime_error("launcher controls are not ready");
            windowIdentity(window, pid, creation, argv[4]);
            if (isLauncherVersionsPage(automation.Get(), root.Get(), pid, false) && productElement) {
                std::wstring prod = nameOf(productElement.Get());
                std::cout << "{\"kind\":\"launcher_versions_page\",\"product\":" << quote(prod) << "}\n";
                return 0;
            }
            std::cout << "{\"kind\":\"launcher_initializing\",\"reason\":\"missing_launcher_controls\"}\n"; return 0;
        }
        std::wstring product = nameOf(productElement.Get());
        std::wstring name = nameOf(play.Get()); BOOL enabled = FALSE;
        check(play->get_CurrentIsEnabled(&enabled), "Play enabled state missing");
        windowIdentity(window, pid, creation, argv[4]);
        if (action == L"play") {
            if (argc != 6 || !equalsIgnoreCase(product, argv[5])) throw std::runtime_error("selected product does not match inspected Live product");
            if (!enabled || _wcsicmp(name.c_str(), L"play")) throw std::runtime_error("launcher is not in English Play-ready state; do not activate another operation");
            windowIdentity(window, pid, creation, argv[4]);
            ComPtr<IUIAutomationInvokePattern> invoke;
            check(play->GetCurrentPatternAs(UIA_InvokePatternId, IID_PPV_ARGS(&invoke)), "Play InvokePattern not available");
            check(invoke->Invoke(), "Play invocation failed");
        }
        std::cout << "{\"kind\":\"launcher\",\"product\":" << quote(product) << ",\"button\":" << quote(name) << ",\"enabled\":" << (enabled ? "true" : "false");
        if (action == L"play") std::cout << ",\"play_requested\":true";
        std::cout << "}\n"; return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n'; return 1;
    }
}
