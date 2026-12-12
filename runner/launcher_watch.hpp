#pragma once
// Event-driven UIA state watcher for EDLaunch.exe.
// Subscribes to WPF UIA PropertyChanged + StructureChanged events and waits on the
// target process handle (SYNCHRONIZE only), emitting deduplicated JSON lines on stdout
// strictly when launcher state changes or the launcher exits.

class LauncherUiaEventSink final
    : public IUIAutomationPropertyChangedEventHandler
    , public IUIAutomationStructureChangedEventHandler {
public:
    explicit LauncherUiaEventSink(HANDLE dirtyEvent) : refCount_(1), dirtyEvent_(dirtyEvent) {}

    ULONG STDMETHODCALLTYPE AddRef() override {
        return static_cast<ULONG>(InterlockedIncrement(&refCount_));
    }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG n = static_cast<ULONG>(InterlockedDecrement(&refCount_));
        if (n == 0) delete this;
        return n;
    }
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        if (riid == __uuidof(IUnknown) || riid == __uuidof(IUIAutomationPropertyChangedEventHandler)) {
            *ppv = static_cast<IUIAutomationPropertyChangedEventHandler*>(this);
            AddRef();
            return S_OK;
        }
        if (riid == __uuidof(IUIAutomationStructureChangedEventHandler)) {
            *ppv = static_cast<IUIAutomationStructureChangedEventHandler*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    HRESULT STDMETHODCALLTYPE HandlePropertyChangedEvent(IUIAutomationElement*, PROPERTYID, VARIANT) override {
        if (dirtyEvent_) SetEvent(dirtyEvent_);
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE HandleStructureChangedEvent(IUIAutomationElement*, StructureChangeType, SAFEARRAY*) override {
        if (dirtyEvent_) SetEvent(dirtyEvent_);
        return S_OK;
    }

private:
    volatile LONG refCount_;
    HANDLE dirtyEvent_;
};

static DWORD WINAPI stdinCloseWatcherThread(LPVOID param) {
    HANDLE stopEvent = reinterpret_cast<HANDLE>(param);
    HANDLE hIn = GetStdHandle(STD_INPUT_HANDLE);
    if (!hIn || hIn == INVALID_HANDLE_VALUE) return 0;
    char buf[16];
    DWORD read = 0;
    while (ReadFile(hIn, buf, sizeof(buf), &read, nullptr) && read > 0) {
        for (DWORD i = 0; i < read; ++i) {
            if (buf[i] == 'q' || buf[i] == 'Q') {
                SetEvent(stopEvent);
                return 0;
            }
        }
    }
    SetEvent(stopEvent);
    return 0;
}

static int runLauncherWatchLoop(IUIAutomation* automation, IUIAutomationElement* root, HWND window,
                                DWORD pid, ULONGLONG creation, const std::wstring& exePath) {
    HANDLE hProc = OpenProcess(SYNCHRONIZE, FALSE, pid);
    if (!hProc) throw std::runtime_error("launcher process handle unavailable");
    HANDLE dirtyEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    HANDLE stopEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!dirtyEvent || !stopEvent) {
        if (dirtyEvent) CloseHandle(dirtyEvent);
        if (stopEvent) CloseHandle(stopEvent);
        CloseHandle(hProc);
        throw std::runtime_error("watch event creation failed");
    }

    HANDLE stdinThread = CreateThread(nullptr, 0, stdinCloseWatcherThread, stopEvent, 0, nullptr);
    LauncherUiaEventSink* sink = new LauncherUiaEventSink(dirtyEvent);

    std::string lastJson;
    auto emitIfChanged = [&]() -> bool {
        if (!IsWindow(window)) return false;
        try {
            windowIdentity(window, pid, creation, exePath);
            std::string cur = buildLauncherStateJson(automation, root, pid);
            if (cur != lastJson) {
                lastJson = cur;
                std::cout << cur << "\n" << std::flush;
            }
            return true;
        } catch (...) {
            return IsWindow(window) != FALSE;
        }
    };

    // Emit initial state immediately (~0.5s) before subscribing to WPF subtree events.
    emitIfChanged();

    SAFEARRAYBOUND bound{3, 0};
    SAFEARRAY* props = SafeArrayCreate(VT_I4, 1, &bound);
    if (props) {
        LONG idx0 = 0, idx1 = 1, idx2 = 2;
        PROPERTYID p0 = UIA_NamePropertyId;
        PROPERTYID p1 = UIA_IsEnabledPropertyId;
        PROPERTYID p2 = UIA_IsOffscreenPropertyId;
        SafeArrayPutElement(props, &idx0, &p0);
        SafeArrayPutElement(props, &idx1, &p1);
        SafeArrayPutElement(props, &idx2, &p2);
        automation->AddPropertyChangedEventHandler(root, TreeScope_Subtree, nullptr, sink, props);
        SafeArrayDestroy(props);
    }
    automation->AddStructureChangedEventHandler(root, TreeScope_Subtree, nullptr, sink);
    HANDLE waits[3] = {hProc, stopEvent, dirtyEvent};
    while (true) {
        DWORD w = WaitForMultipleObjects(3, waits, FALSE, 15000);
        if (w == WAIT_OBJECT_0) {
            std::cout << "{\"kind\":\"launcher_exited\"}\n" << std::flush;
            break;
        }
        if (w == WAIT_OBJECT_0 + 1) {
            break;
        }
        if (w == WAIT_OBJECT_0 + 2) {
            ResetEvent(dirtyEvent);
            // Coalesce burst WPF UIA updates over 250ms without competing with active actions.
            DWORD w2 = WaitForMultipleObjects(2, waits, FALSE, 250);
            if (w2 == WAIT_OBJECT_0) {
                std::cout << "{\"kind\":\"launcher_exited\"}\n" << std::flush;
                break;
            }
            if (w2 == WAIT_OBJECT_0 + 1) break;
            ResetEvent(dirtyEvent);
        }
        if (!emitIfChanged()) {
            std::cout << "{\"kind\":\"launcher_exited\"}\n" << std::flush;
            break;
        }
    }

    automation->RemoveAllEventHandlers();
    sink->Release();
    if (stdinThread) {
        CancelSynchronousIo(stdinThread);
        WaitForSingleObject(stdinThread, 200);
        CloseHandle(stdinThread);
    }
    CloseHandle(dirtyEvent);
    CloseHandle(stopEvent);
    CloseHandle(hProc);
    return 0;
}
