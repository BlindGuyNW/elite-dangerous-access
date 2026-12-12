#pragma once
// Structured read-only UIA state extraction and safe allowlisted UIA actions for EDLaunch.exe.
// Strictly read-only inspection + non-destructive UIA patterns (never reads passwords/emails,
// never invokes uninstall, logout, or account unlink).

static bool isOnscreenElement(IUIAutomationElement* el) {
    if (!el) return false;
    BOOL off = TRUE;
    return SUCCEEDED(el->get_CurrentIsOffscreen(&off)) && !off;
}

static bool isEnabledElement(IUIAutomationElement* el) {
    if (!el) return false;
    BOOL en = FALSE;
    return SUCCEEDED(el->get_CurrentIsEnabled(&en)) && en;
}

static bool matchesAnyLabel(const std::wstring& candidate, const wchar_t* const* labels, size_t count) {
    std::wstring trimmed = trimWhitespace(candidate);
    if (trimmed.empty()) return false;
    for (size_t i = 0; i < count; ++i) {
        if (equalsIgnoreCase(trimmed, labels[i])) return true;
    }
    return false;
}

static bool isAllowlistedPrimaryButtonLabel(const std::wstring& label) {
    // Allowlist safe Play / Update / Install labels across all Frontier EDLaunch locales.
    // Purchase/Upgrade/Cancel/Uninstall labels remain strictly excluded.
    static const wchar_t* const kAllowed[] = {
        // English
        L"play", L"update", L"install",
        // Deutsch
        L"spielen", L"aktualisieren", L"installieren",
        // Francais
        L"jouer", L"mise \u00e0 jour", L"mettre \u00e0 jour", L"installer",
        // Espanol
        L"jugar", L"actualizar", L"instalar",
        // Portugues
        L"jogar", L"atualizar",
        // Russian
        L"\u0438\u0433\u0440\u0430\u0442\u044c", L"\u043e\u0431\u043d\u043e\u0432\u0438\u0442\u044c", L"\u0443\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c",
    };
    return matchesAnyLabel(label, kAllowed, sizeof(kAllowed) / sizeof(kAllowed[0]));
}

static bool isAllowlistedVersionsButtonLabel(const std::wstring& label) {
    static const wchar_t* const kAllowed[] = {
        L"versions",
        L"versionen",
        L"versiones",
        L"vers\u00f5es",
        L"versoes",
        L"\u0432\u0435\u0440\u0441\u0438\u0438",
    };
    return matchesAnyLabel(label, kAllowed, sizeof(kAllowed) / sizeof(kAllowed[0]));
}

static bool isLocalizedBackButtonLabel(const std::wstring& label) {
    static const wchar_t* const kLabels[] = {
        L"back",
        L"zur\u00fcck",
        L"retour",
        L"atr\u00e1s",
        L"volver",
        L"voltar",
        L"\u043d\u0430\u0437\u0430\u0434",
    };
    return matchesAnyLabel(label, kLabels, sizeof(kLabels) / sizeof(kLabels[0]));
}

static bool isLocalizedSettingsMenuLabel(const std::wstring& label) {
    static const wchar_t* const kLabels[] = {
        L"settings",
        L"einstellungen",
        L"param\u00e8tres",
        L"configuraci\u00f3n",
        L"ajustes",
        L"configura\u00e7\u00f5es",
        L"defini\u00e7\u00f5es",
        L"\u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438",
    };
    return matchesAnyLabel(label, kLabels, sizeof(kLabels) / sizeof(kLabels[0]));
}

static ComPtr<IUIAutomationElement> findLauncherBackButton(IUIAutomation* automation, IUIAutomationElement* root,
                                                           DWORD pid, bool requireEnabled) {
    try {
        auto byId = optionalById(automation, root, L"PART_BackBtn");
        if (byId && isOnscreenElement(byId.Get()) && (!requireEnabled || isEnabledElement(byId.Get()))) {
            return byId;
        }
    } catch (...) {}
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_ButtonControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    HRESULT hr = automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond);
    VariantClear(&vt);
    if (FAILED(hr)) return {};
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(root->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return {};
    int len = 0;
    if (FAILED(items->get_Length(&len))) return {};
    ComPtr<IUIAutomationElement> match;
    int count = 0;
    for (int i = 0; i < len; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el) continue;
        if (!currentVisibleElement(el.Get(), UIA_ButtonControlTypeId, pid, requireEnabled)) continue;
        std::wstring label;
        try { label = trimWhitespace(nameOf(el.Get())); } catch (...) { continue; }
        if (!isLocalizedBackButtonLabel(label)) continue;
        match = el;
        ++count;
    }
    return count == 1 ? match : ComPtr<IUIAutomationElement>{};
}

static std::wstring safeTextById(IUIAutomation* automation, IUIAutomationElement* root, const wchar_t* id) {
    try {
        auto el = optionalById(automation, root, id);
        if (!el || !isOnscreenElement(el.Get())) return L"";
        return nameOf(el.Get());
    } catch (...) {
        return L"";
    }
}

static std::wstring safeAnyTextById(IUIAutomation* automation, IUIAutomationElement* root, const wchar_t* id) {
    try {
        auto el = optionalById(automation, root, id);
        if (!el) return L"";
        return nameOf(el.Get());
    } catch (...) {
        return L"";
    }
}

static std::wstring collectVisibleDescendantText(IUIAutomation* automation, IUIAutomationElement* scope) {
    if (!scope) return L"";
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_TextControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    if (FAILED(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond))) return L"";
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(scope->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return L"";
    int len = 0; items->get_Length(&len);
    std::wstring joined;
    std::wstring last;
    for (int i = 0; i < len && i < 20; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el || !isOnscreenElement(el.Get())) continue;
        std::wstring txt;
        try { txt = nameOf(el.Get()); } catch (...) { continue; }
        if (txt.empty() || txt == last) continue;
        if (!joined.empty()) joined += L" | ";
        joined += txt;
        last = txt;
    }
    return joined;
}

static std::vector<std::wstring> collectVersionNames(IUIAutomation* automation, IUIAutomationElement* root, DWORD pid) {
    std::vector<std::wstring> out;
    ComPtr<IUIAutomationElement> scope;
    try { scope = optionalById(automation, root, L"PART_ProjectSelectionUserCtrl"); } catch (...) {}
    if (!scope) {
        try { scope = optionalById(automation, root, L"PART_ScrollViewer"); } catch (...) {}
    }
    if (!scope) {
        try { scope = optionalById(automation, root, L"MainFrame"); } catch (...) {}
    }
    if (!scope) scope = root;
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_TextControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    if (FAILED(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond))) return out;
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(scope->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return out;
    int len = 0; items->get_Length(&len);
    for (int i = 0; i < len && i < 160; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el) continue;
        if (!currentVisibleElement(el.Get(), UIA_TextControlTypeId, pid, false)) continue;
        std::wstring txt;
        try { txt = trimWhitespace(nameOf(el.Get())); } catch (...) { continue; }
        if (txt.empty() || txt.size() > 140) continue;
        // Skip header/footer/status chrome and card status badges.
        if (equalsIgnoreCase(txt, L"versions") || equalsIgnoreCase(txt, L"select version") ||
            equalsIgnoreCase(txt, L"back") || equalsIgnoreCase(txt, L"connected as") ||
            equalsIgnoreCase(txt, L"my arx") || equalsIgnoreCase(txt, L"choose version") ||
            equalsIgnoreCase(txt, L"ready") || equalsIgnoreCase(txt, L"not installed") ||
            equalsIgnoreCase(txt, L"installed") || equalsIgnoreCase(txt, L"update required") ||
            equalsIgnoreCase(txt, L"upgrade") || equalsIgnoreCase(txt, L"install") ||
            equalsIgnoreCase(txt, L"purchase") || equalsIgnoreCase(txt, L"buy")) continue;
        if (txt.rfind(L"Server Status", 0) == 0 || txt.rfind(L"Launcher version", 0) == 0) continue;
        bool dup = false;
        for (const auto& existing : out) {
            if (equalsIgnoreCase(existing, txt)) { dup = true; break; }
        }
        if (!dup) out.push_back(txt);
    }
    return out;
}

struct OptionState {
    std::wstring id;
    std::wstring label;
    bool checked = false;
    bool enabled = false;
    bool visible = false;
};

static std::vector<OptionState> collectOptions(IUIAutomation* automation, IUIAutomationElement* root) {
    static const wchar_t* const kOptionIds[] = {
        L"PART_MultiThreadDownloadCB",
        L"PART_CacheCheckCB",
        L"PART_VirtualCacheCB",
        L"PART_CheckForXInputCB",
    };
    std::vector<OptionState> out;
    for (const wchar_t* id : kOptionIds) {
        ComPtr<IUIAutomationElement> el;
        try { el = optionalById(automation, root, id); } catch (...) { continue; }
        if (!el) continue;
        OptionState st;
        st.id = id;
        try { st.label = nameOf(el.Get()); } catch (...) {}
        st.enabled = isEnabledElement(el.Get());
        st.visible = isOnscreenElement(el.Get());
        ComPtr<IUIAutomationTogglePattern> tog;
        if (SUCCEEDED(el->GetCurrentPatternAs(UIA_TogglePatternId, IID_PPV_ARGS(&tog))) && tog) {
            ToggleState ts = ToggleState_Off;
            if (SUCCEEDED(tog->get_CurrentToggleState(&ts))) {
                st.checked = (ts == ToggleState_On);
            }
        }
        out.push_back(st);
    }
    return out;
}

struct LanguageState {
    std::wstring label;
    bool selected = false;
    bool enabled = false;
};

static std::vector<LanguageState> collectLanguages(IUIAutomation* automation, IUIAutomationElement* root) {
    std::vector<LanguageState> out;
    ComPtr<IUIAutomationElement> scope;
    try { scope = optionalById(automation, root, L"PART_LanguagePanel"); } catch (...) {}
    if (!scope) {
        try { scope = optionalById(automation, root, L"DynSettingsFrame"); } catch (...) {}
    }
    if (!scope) scope = root;
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_RadioButtonControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    if (FAILED(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond))) return out;
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(scope->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return out;
    int len = 0; items->get_Length(&len);
    for (int i = 0; i < len && i < 40; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el || !isOnscreenElement(el.Get())) continue;
        LanguageState st;
        try { st.label = trimWhitespace(nameOf(el.Get())); } catch (...) {}
        st.enabled = isEnabledElement(el.Get());
        ComPtr<IUIAutomationSelectionItemPattern> sel;
        if (SUCCEEDED(el->GetCurrentPatternAs(UIA_SelectionItemPatternId, IID_PPV_ARGS(&sel))) && sel) {
            BOOL isSel = FALSE;
            if (SUCCEEDED(sel->get_CurrentIsSelected(&isSel))) st.selected = (isSel != FALSE);
        }
        if (!st.label.empty()) out.push_back(st);
    }
    return out;
}

struct NewsArticle {
    std::wstring section;
    std::wstring title;
    std::wstring date;
    std::wstring body;
};

static void collectNewsSection(IUIAutomation* automation, IUIAutomationElement* root,
                               const wchar_t* containerId, const wchar_t* sectionName,
                               std::vector<NewsArticle>& out) {
    ComPtr<IUIAutomationElement> box;
    try { box = optionalById(automation, root, containerId); } catch (...) { return; }
    if (!box) return;
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_TextControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    if (FAILED(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond))) return;
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(box->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return;
    int len = 0; items->get_Length(&len);
    NewsArticle cur;
    bool hasCur = false;
    for (int i = 0; i < len && out.size() < 24; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el) continue;
        BSTR aidB = nullptr; el->get_CurrentAutomationId(&aidB);
        std::wstring aid = aidB ? std::wstring(aidB, SysStringLen(aidB)) : L"";
        if (aidB) SysFreeString(aidB);
        std::wstring txt;
        try { txt = nameOf(el.Get()); } catch (...) { continue; }
        if (txt.empty()) continue;
        if (aid == L"PART_TitleLabel") {
            if (equalsIgnoreCase(txt, L"state of the galaxy") || equalsIgnoreCase(txt, L"in the store")) continue;
            if (hasCur && !cur.title.empty()) out.push_back(cur);
            cur = NewsArticle{sectionName, txt, L"", L""};
            hasCur = true;
        } else if (aid == L"PART_TextBlock" && hasCur) {
            if (cur.body.empty()) cur.body = txt;
        } else if (aid.empty() && hasCur && cur.date.empty() && txt.size() <= 24 && txt != cur.title && txt != cur.body) {
            cur.date = txt;
        }
    }
    if (hasCur && !cur.title.empty()) out.push_back(cur);
}

static void emitOptionsJson(std::ostream& os, const std::vector<OptionState>& options) {
    os << "[";
    for (size_t i = 0; i < options.size(); ++i) {
        if (i) os << ",";
        os << "{\"id\":" << quote(options[i].id)
           << ",\"label\":" << quote(options[i].label)
           << ",\"checked\":" << (options[i].checked ? "true" : "false")
           << ",\"enabled\":" << (options[i].enabled ? "true" : "false")
           << ",\"visible\":" << (options[i].visible ? "true" : "false") << "}";
    }
    os << "]";
}

static void emitLanguagesJson(std::ostream& os, const std::vector<LanguageState>& langs) {
    os << "[";
    for (size_t i = 0; i < langs.size(); ++i) {
        if (i) os << ",";
        os << "{\"label\":" << quote(langs[i].label)
           << ",\"selected\":" << (langs[i].selected ? "true" : "false")
           << ",\"enabled\":" << (langs[i].enabled ? "true" : "false") << "}";
    }
    os << "]";
}

static bool isLauncherVersionsPage(IUIAutomation* automation, IUIAutomationElement* root,
                                   bool playVis, bool optVis, bool langVis, bool valVis, bool checkUpdVis,
                                   bool loginVis, bool steamVis, IUIAutomationElement* backBtn) {
    if (playVis || optVis || langVis || valVis || checkUpdVis || loginVis || steamVis) return false;
    try {
        auto projSel = optionalById(automation, root, L"PART_ProjectSelectionUserCtrl");
        if (projSel && isOnscreenElement(projSel.Get())) return true;
    } catch (...) {}
    return backBtn != nullptr && isOnscreenElement(backBtn);
}

static bool isLauncherVersionsPage(IUIAutomation* automation, IUIAutomationElement* root, DWORD pid, bool requireEnabledBack) {
    ComPtr<IUIAutomationElement> play, optBtn, langBtn, valBtn, checkUpdBtn, loginBtn, linkedStore, storeLogin;
    try { play = optionalById(automation, root, L"PART_BigBtn"); } catch (...) {}
    try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
    try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
    try { valBtn = optionalById(automation, root, L"PART_ValidateBtn"); } catch (...) {}
    try { checkUpdBtn = optionalById(automation, root, L"PART_CheckForUpdatesBtn"); } catch (...) {}
    try { loginBtn = optionalById(automation, root, L"PART_LogInBtn"); } catch (...) {}
    try { linkedStore = optionalById(automation, root, linkedStoreId); } catch (...) {}
    try { storeLogin = optionalById(automation, root, storeLoginId); } catch (...) {}
    auto backBtn = findLauncherBackButton(automation, root, pid, requireEnabledBack);
    return isLauncherVersionsPage(
        automation, root,
        isOnscreenElement(play.Get()),
        isOnscreenElement(optBtn.Get()),
        isOnscreenElement(langBtn.Get()),
        isOnscreenElement(valBtn.Get()),
        isOnscreenElement(checkUpdBtn.Get()),
        isOnscreenElement(loginBtn.Get()),
        isOnscreenElement(linkedStore.Get()) || isOnscreenElement(storeLogin.Get()),
        backBtn.Get());
}

static std::string buildLauncherStateJson(IUIAutomation* automation, IUIAutomationElement* root, DWORD pid) {
    ComPtr<IUIAutomationElement> play, manage, smallBtn, validateBtn, checkUpdBtn, backBtn, optBtn, langBtn, loginBtn, linkedStore, storeLogin, dlCtrl;
    try { play = optionalById(automation, root, L"PART_BigBtn"); } catch (...) {}
    try { manage = optionalById(automation, root, L"PART_ManageBtn"); } catch (...) {}
    try { smallBtn = optionalById(automation, root, L"PART_SmallBtn"); } catch (...) {}
    try { validateBtn = optionalById(automation, root, L"PART_ValidateBtn"); } catch (...) {}
    try { checkUpdBtn = optionalById(automation, root, L"PART_CheckForUpdatesBtn"); } catch (...) {}
    try { backBtn = optionalById(automation, root, L"PART_BackBtn"); } catch (...) {}
    try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
    try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
    try { loginBtn = optionalById(automation, root, L"PART_LogInBtn"); } catch (...) {}
    try { linkedStore = optionalById(automation, root, linkedStoreId); } catch (...) {}
    try { storeLogin = optionalById(automation, root, storeLoginId); } catch (...) {}
    try { dlCtrl = optionalById(automation, root, L"PART_DownloadInfoUserCtrl"); } catch (...) {}

    bool playVis = isOnscreenElement(play.Get());
    bool valVis = isOnscreenElement(validateBtn.Get());
    bool checkUpdVis = isOnscreenElement(checkUpdBtn.Get());
    bool optVis = isOnscreenElement(optBtn.Get());
    bool langVis = isOnscreenElement(langBtn.Get());
    bool loginVis = isOnscreenElement(loginBtn.Get());
    bool steamVis = isOnscreenElement(linkedStore.Get()) || isOnscreenElement(storeLogin.Get());
    auto versionsBack = findLauncherBackButton(automation, root, pid, false);

    std::wstring page = L"initializing";
    if (steamVis) page = L"steam_confirm";
    else if (loginVis) page = L"login_required";
    else if (optVis || langVis) page = L"settings";
    else if (valVis || checkUpdVis) page = L"manage";
    else if (isLauncherVersionsPage(automation, root, playVis, optVis, langVis, valVis, checkUpdVis, loginVis, steamVis, versionsBack.Get())) page = L"versions";
    else if (playVis) page = L"front";

    auto versions = (page == L"versions") ? collectVersionNames(automation, root, pid) : std::vector<std::wstring>{};

    std::wstring playLabel = play ? nameOf(play.Get()) : L"";
    bool playEnabled = playVis && isEnabledElement(play.Get());

    auto options = collectOptions(automation, root);
    auto languages = collectLanguages(automation, root);
    std::vector<NewsArticle> news;
    if (page == L"front" || page == L"manage") {
        collectNewsSection(automation, root, L"PART_GalnetNewsPresentation", L"GalNet", news);
        collectNewsSection(automation, root, L"PART_CommunityNewsPresentation", L"Community News", news);
        collectNewsSection(automation, root, L"PART_CommunityGoalsPresentation", L"Community Goals", news);
    }

    std::ostringstream os;
    os << "{\"kind\":\"launcher_state\""
       << ",\"page\":" << quote(page)
       << ",\"server_status\":" << quote(safeAnyTextById(automation, root, L"PART_ServerStatus"))
       << ",\"launcher_version\":" << quote(safeAnyTextById(automation, root, L"PART_LauncherVersion"))
       << ",\"selected_product\":" << quote(safeAnyTextById(automation, root, L"PART_ProjectName"))
       << ",\"registered_name\":" << quote(safeAnyTextById(automation, root, L"PART_RegisteredName"))
       << ",\"arx_balance\":" << quote(safeAnyTextById(automation, root, L"PART_ArxBalanceValue"))
       << ",\"download_text\":" << quote(collectVisibleDescendantText(automation, dlCtrl.Get()))
       << ",\"login_required\":" << ((loginVis || steamVis) ? "true" : "false")
       << ",\"primary_button\":{\"label\":" << quote(playLabel)
       << ",\"enabled\":" << (playEnabled ? "true" : "false")
       << ",\"visible\":" << (playVis ? "true" : "false") << "}"
       << ",\"versions\":[";
    for (size_t i = 0; i < versions.size(); ++i) {
        if (i) os << ",";
        os << quote(versions[i]);
    }
    os << "],\"options\":";
    emitOptionsJson(os, options);
    os << ",\"languages\":";
    emitLanguagesJson(os, languages);
    os << ",\"news\":[";
    for (size_t i = 0; i < news.size(); ++i) {
        if (i) os << ",";
        os << "{\"section\":" << quote(news[i].section)
           << ",\"title\":" << quote(news[i].title)
           << ",\"date\":" << quote(news[i].date)
           << ",\"body\":" << quote(news[i].body) << "}";
    }
    os << "]}";
    return os.str();
}

static void emitLauncherStateJson(IUIAutomation* automation, IUIAutomationElement* root, DWORD pid) {
    std::cout << buildLauncherStateJson(automation, root, pid) << "\n";
}

static BOOL CALLBACK enumerateAllPidWindows(HWND hwnd, LPARAM param) {
    auto& target = *reinterpret_cast<TargetWindows*>(param);
    DWORD wpid = 0;
    GetWindowThreadProcessId(hwnd, &wpid);
    if (wpid == target.pid && IsWindowVisible(hwnd)) {
        target.values.push_back(hwnd);
    }
    return TRUE;
}

static ComPtr<IUIAutomationElement> findSettingsMenuItemInScope(IUIAutomation* automation, IUIAutomationElement* scope) {
    if (!scope) return {};
    try {
        auto byId = optionalById(automation, scope, L"PART_MenuItemSettings");
        if (byId && isOnscreenElement(byId.Get())) return byId;
    } catch (...) {}
    VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_MenuItemControlTypeId;
    ComPtr<IUIAutomationCondition> cond;
    if (FAILED(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond))) return {};
    ComPtr<IUIAutomationElementArray> items;
    if (FAILED(scope->FindAll(TreeScope_Descendants, cond.Get(), &items)) || !items) return {};
    int len = 0; items->get_Length(&len);
    for (int i = 0; i < len; ++i) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(items->GetElement(i, &el)) || !el) continue;
        if (!isOnscreenElement(el.Get())) continue;
        BSTR aidB = nullptr; el->get_CurrentAutomationId(&aidB);
        std::wstring aid = aidB ? std::wstring(aidB, SysStringLen(aidB)) : L"";
        if (aidB) SysFreeString(aidB);
        if (aid == L"PART_MenuItemSettings") return el;
        std::wstring lbl;
        try { lbl = trimWhitespace(nameOf(el.Get())); } catch (...) {}
        if (isLocalizedSettingsMenuLabel(lbl)) return el;
    }
    return {};
}

static ComPtr<IUIAutomationElement> findMenuItemSettingsAcrossDesktop(IUIAutomation* automation, IUIAutomationElement* root, DWORD pid) {
    if (auto local = findSettingsMenuItemInScope(automation, root)) return local;
    // WPF ContextMenu renders in an owned PopupRoot HWND belonging to the same PID!
    TargetWindows allWins{pid, {}};
    EnumWindows(enumerateAllPidWindows, reinterpret_cast<LPARAM>(&allWins));
    for (HWND h : allWins.values) {
        ComPtr<IUIAutomationElement> el;
        if (FAILED(automation->ElementFromHandle(h, &el)) || !el) continue;
        if (auto found = findSettingsMenuItemInScope(automation, el.Get())) return found;
    }
    return {};
}

static bool returnLauncherToFront(IUIAutomation* automation, IUIAutomationElement* root, HWND window,
                                  DWORD pid, ULONGLONG creation, const std::wstring& exePath) {
    for (int step = 0; step < 3; ++step) {
        ComPtr<IUIAutomationElement> play;
        try { play = optionalById(automation, root, L"PART_BigBtn"); } catch (...) {}
        if (isOnscreenElement(play.Get())) return true;
        auto bk = findLauncherBackButton(automation, root, pid, true);
        if (!bk || !isOnscreenElement(bk.Get())) break;
        windowIdentity(window, pid, creation, exePath);
        invokeElement(bk.Get(), "back button invoke failed");
        for (int wait = 0; wait < 25; ++wait) {
            Sleep(100);
            try { play = optionalById(automation, root, L"PART_BigBtn"); } catch (...) {}
            if (isOnscreenElement(play.Get())) return true;
        }
    }
    return false;
}

static ComPtr<IUIAutomationElement> ensureGlobalSettingsOpen(IUIAutomation* automation, IUIAutomationElement* root,
                                                             HWND window, DWORD pid, ULONGLONG creation,
                                                             const std::wstring& exePath) {
    ComPtr<IUIAutomationElement> optBtn;
    try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
    if (isOnscreenElement(optBtn.Get())) return optBtn;
    ComPtr<IUIAutomationElement> langBtn;
    try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
    if (isOnscreenElement(langBtn.Get())) return optBtn;

    returnLauncherToFront(automation, root, window, pid, creation, exePath);
    std::vector<ComPtr<IUIAutomationElement>> triggers;
    try {
        auto arrow = optionalById(automation, root, L"PART_MenuArrowDown");
        if (arrow && isOnscreenElement(arrow.Get())) triggers.push_back(arrow);
    } catch (...) {}
    try {
        auto reg = optionalById(automation, root, L"PART_RegisteredName");
        if (reg && isOnscreenElement(reg.Get())) triggers.push_back(reg);
    } catch (...) {}
    if (triggers.empty()) throw std::runtime_error("registered user menu trigger not found");

    HWND savedFg = GetForegroundWindow();
    ComPtr<IUIAutomationElement> menuItem;
    bool usedForegroundClick = false;
    for (int pass = 0; pass < 2 && !menuItem; ++pass) {
        for (auto& trig : triggers) {
            RECT rc{};
            if (FAILED(trig->get_CurrentBoundingRectangle(&rc)) || rc.right <= rc.left || rc.bottom <= rc.top) continue;
            int cx = (rc.left + rc.right) / 2;
            int cy = (rc.top + rc.bottom) / 2;
            windowIdentity(window, pid, creation, exePath);
            if (pass == 1) usedForegroundClick = true;
            // Keep EDLaunch foreground during pass 1 until PART_MenuItemSettings is queried and invoked,
            // otherwise restoring focus early dismisses the WPF ContextMenu popup.
            clickScreenPointInWindow(window, cx, cy, pass == 1, false);
            for (int w = 0; w < 10; ++w) {
                Sleep(80);
                menuItem = findMenuItemSettingsAcrossDesktop(automation, root, pid);
                if (menuItem) break;
            }
            if (menuItem) break;
        }
    }
    if (!menuItem) {
        if (usedForegroundClick && savedFg && savedFg != window && IsWindow(savedFg)) {
            SetForegroundWindow(savedFg);
        }
        throw std::runtime_error("launcher settings menu item did not open");
    }
    invokeElement(menuItem.Get(), "settings menu item invoke failed");
    if (usedForegroundClick && savedFg && savedFg != window && IsWindow(savedFg)) {
        Sleep(50);
        SetForegroundWindow(savedFg);
    }
    for (int w = 0; w < 30; ++w) {
        Sleep(100);
        try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
        if (isOnscreenElement(optBtn.Get())) return optBtn;
    }
    throw std::runtime_error("launcher global settings page did not appear");
}

static int handleLauncherAction(IUIAutomation* automation, IUIAutomationElement* root, HWND window,
                                DWORD pid, ULONGLONG creation, const std::wstring& exePath,
                                const std::wstring& subAction, const std::wstring& subArg) {
    if (subAction == L"return-front") {
        bool ok = returnLauncherToFront(automation, root, window, pid, creation, exePath);
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"return-front\",\"ok\":" << (ok ? "true" : "false") << "}\n";
        return 0;
    }
    if (subAction == L"play-current") {
        returnLauncherToFront(automation, root, window, pid, creation, exePath);
        ComPtr<IUIAutomationElement> play;
        for (int wait = 0; wait < 30; ++wait) {
            try { play = optionalById(automation, root, L"PART_BigBtn"); } catch (...) { play.Reset(); }
            if (play && isOnscreenElement(play.Get()) && isEnabledElement(play.Get())) break;
            if (wait + 1 < 30) {
                Sleep(200);
                windowIdentity(window, pid, creation, exePath);
            }
        }
        if (!play || !isOnscreenElement(play.Get()) || !isEnabledElement(play.Get())) {
            throw std::runtime_error("primary launcher button is not ready");
        }
        std::wstring lbl = trimWhitespace(nameOf(play.Get()));
        if (!isAllowlistedPrimaryButtonLabel(lbl)) {
            throw std::runtime_error("primary launcher button label is not allowlisted");
        }
        windowIdentity(window, pid, creation, exePath);
        invokeElement(play.Get(), "primary launcher button invoke failed");
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"play-current\",\"label\":" << quote(lbl) << ",\"ok\":true}\n";
        return 0;
    }
    if (subAction == L"manage-validate" || subAction == L"manage-check-updates") {
        const wchar_t* targetId = (subAction == L"manage-validate") ? L"PART_ValidateBtn" : L"PART_CheckForUpdatesBtn";
        ComPtr<IUIAutomationElement> btn;
        try { btn = optionalById(automation, root, targetId); } catch (...) {}
        if (!isOnscreenElement(btn.Get())) {
            returnLauncherToFront(automation, root, window, pid, creation, exePath);
            auto manage = optionalById(automation, root, L"PART_ManageBtn");
            if (!manage || !isOnscreenElement(manage.Get())) throw std::runtime_error("manage settings button unavailable");
            windowIdentity(window, pid, creation, exePath);
            invokeElement(manage.Get(), "manage button invoke failed");
            for (int i = 0; i < 20; ++i) {
                Sleep(100);
                try { btn = optionalById(automation, root, targetId); } catch (...) {}
                if (isOnscreenElement(btn.Get())) break;
            }
        }
        if (!btn || !isOnscreenElement(btn.Get()) || !isEnabledElement(btn.Get())) {
            throw std::runtime_error("target manage action button is not available");
        }
        windowIdentity(window, pid, creation, exePath);
        invokeElement(btn.Get(), "manage action invoke failed");
        Sleep(150);
        bool returnedFront = false;
        try {
            returnedFront = returnLauncherToFront(automation, root, window, pid, creation, exePath);
        } catch (...) {
            returnedFront = false;
        }
        std::cout << "{\"kind\":\"launcher_action\",\"action\":" << quote(subAction)
                  << ",\"ok\":true,\"returned_front\":" << (returnedFront ? "true" : "false") << "}\n";
        return 0;
    }
    if (subAction == L"list-versions") {
        bool openedHere = false;
        if (!isLauncherVersionsPage(automation, root, pid, true)) {
            returnLauncherToFront(automation, root, window, pid, creation, exePath);
            auto smallBtn = optionalById(automation, root, L"PART_SmallBtn");
            if (!smallBtn || !isOnscreenElement(smallBtn.Get()) || !isEnabledElement(smallBtn.Get())) {
                throw std::runtime_error("versions button is not available");
            }
            windowIdentity(window, pid, creation, exePath);
            invokeElement(smallBtn.Get(), "versions button invoke failed");
            openedHere = true;
            for (int i = 0; i < 40; ++i) {
                Sleep(100);
                if (isLauncherVersionsPage(automation, root, pid, false)) {
                    auto cur = collectVersionNames(automation, root, pid);
                    if (!cur.empty()) break;
                }
            }
        }
        auto versions = collectVersionNames(automation, root, pid);
        if (openedHere) {
            returnLauncherToFront(automation, root, window, pid, creation, exePath);
        }
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"list-versions\",\"versions\":[";
        for (size_t i = 0; i < versions.size(); ++i) {
            if (i) std::cout << ",";
            std::cout << quote(versions[i]);
        }
        std::cout << "]}\n";
        return 0;
    }
    if (subAction == L"open-settings") {
        auto optBtn = ensureGlobalSettingsOpen(automation, root, window, pid, creation, exePath);
        if (!isOnscreenElement(optBtn.Get())) {
            try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
        }
        if (!isOnscreenElement(optBtn.Get())) throw std::runtime_error("launcher global settings page did not appear");
        invokeElement(optBtn.Get(), "options tab invoke failed");
        Sleep(250);
        auto options = collectOptions(automation, root);
        std::vector<LanguageState> langs;
        ComPtr<IUIAutomationElement> langBtn;
        try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
        if (isOnscreenElement(langBtn.Get())) {
            invokeElement(langBtn.Get(), "language tab invoke failed");
            for (int w = 0; w < 15; ++w) {
                Sleep(100);
                langs = collectLanguages(automation, root);
                if (!langs.empty()) break;
            }
            invokeElement(optBtn.Get(), "options tab restore invoke failed");
            Sleep(150);
        }
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"open-settings\",\"options\":";
        emitOptionsJson(std::cout, options);
        std::cout << ",\"languages\":";
        emitLanguagesJson(std::cout, langs);
        std::cout << "}\n";
        return 0;
    }
    if (subAction == L"toggle-option") {
        if (subArg != L"PART_MultiThreadDownloadCB" && subArg != L"PART_CacheCheckCB" &&
            subArg != L"PART_VirtualCacheCB" && subArg != L"PART_CheckForXInputCB") {
            throw std::runtime_error("option id is not allowlisted");
        }
        ComPtr<IUIAutomationElement> optBtn;
        try { optBtn = optionalById(automation, root, L"PART_OptionsBtn"); } catch (...) {}
        if (!isOnscreenElement(optBtn.Get())) {
            optBtn = ensureGlobalSettingsOpen(automation, root, window, pid, creation, exePath);
        }
        if (isOnscreenElement(optBtn.Get())) {
            invokeElement(optBtn.Get(), "options tab invoke failed");
            Sleep(150);
        }
        auto cb = optionalById(automation, root, subArg.c_str());
        if (!cb || !isOnscreenElement(cb.Get()) || !isEnabledElement(cb.Get())) {
            throw std::runtime_error("target option checkbox is not available");
        }
        ComPtr<IUIAutomationTogglePattern> tog;
        check(cb->GetCurrentPatternAs(UIA_TogglePatternId, IID_PPV_ARGS(&tog)), "checkbox TogglePattern missing");
        windowIdentity(window, pid, creation, exePath);
        check(tog->Toggle(), "checkbox toggle failed");
        Sleep(100);
        ToggleState ts = ToggleState_Off;
        tog->get_CurrentToggleState(&ts);
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"toggle-option\",\"id\":" << quote(subArg)
                  << ",\"checked\":" << (ts == ToggleState_On ? "true" : "false") << ",\"ok\":true}\n";
        return 0;
    }
    if (subAction == L"select-language") {
        if (subArg.empty()) throw std::runtime_error("language label required");
        ComPtr<IUIAutomationElement> langBtn;
        try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
        if (!isOnscreenElement(langBtn.Get())) {
            ensureGlobalSettingsOpen(automation, root, window, pid, creation, exePath);
            try { langBtn = optionalById(automation, root, L"PART_LanguageBtn"); } catch (...) {}
        }
        if (!langBtn || !isOnscreenElement(langBtn.Get())) throw std::runtime_error("language tab not open");
        invokeElement(langBtn.Get(), "language tab invoke failed");
        Sleep(250);
        ComPtr<IUIAutomationElement> scope;
        try { scope = optionalById(automation, root, L"PART_LanguagePanel"); } catch (...) {}
        if (!scope) {
            try { scope = optionalById(automation, root, L"DynSettingsFrame"); } catch (...) {}
        }
        if (!scope) scope = root;
        VARIANT vt; VariantInit(&vt); vt.vt = VT_I4; vt.lVal = UIA_RadioButtonControlTypeId;
        ComPtr<IUIAutomationCondition> cond;
        check(automation->CreatePropertyCondition(UIA_ControlTypePropertyId, vt, &cond), "radio cond failed");
        ComPtr<IUIAutomationElementArray> items;
        check(scope->FindAll(TreeScope_Descendants, cond.Get(), &items), "radio lookup failed");
        int len = 0; items->get_Length(&len);
        ComPtr<IUIAutomationElement> match;
        for (int i = 0; i < len; ++i) {
            ComPtr<IUIAutomationElement> el;
            if (FAILED(items->GetElement(i, &el)) || !el || !isOnscreenElement(el.Get())) continue;
            if (equalsIgnoreCase(trimWhitespace(nameOf(el.Get())), subArg)) { match = el; break; }
        }
        if (!match) throw std::runtime_error("language option not found");
        ComPtr<IUIAutomationSelectionItemPattern> sel;
        check(match->GetCurrentPatternAs(UIA_SelectionItemPatternId, IID_PPV_ARGS(&sel)), "SelectionItemPattern missing");
        windowIdentity(window, pid, creation, exePath);
        check(sel->Select(), "language select failed");
        Sleep(100);
        auto applyBtn = optionalById(automation, root, L"PART_ApplyBtn");
        if (applyBtn && isOnscreenElement(applyBtn.Get()) && isEnabledElement(applyBtn.Get())) {
            invokeElement(applyBtn.Get(), "language apply invoke failed");
        }
        std::cout << "{\"kind\":\"launcher_action\",\"action\":\"select-language\",\"label\":" << quote(subArg) << ",\"ok\":true}\n";
        return 0;
    }
    throw std::runtime_error("unknown launcher-action subaction");
}
