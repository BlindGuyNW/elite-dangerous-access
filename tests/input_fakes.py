import threading
import time
from elite_access.input_observation import InputEpochGate
from elite_access.windows_input_observer import ObserverStopProof


class Clock:
    def __init__(self):
        self.value = 1_000_000_000_000
    def __call__(self):
        return self.value
    def advance(self, value=100):
        self.value += value


class FakeObserver:
    def __init__(self, context, owned_handle, *, owner_check, stop, owner_exit_check=None):
        self.context, self.owned_handle = context, owned_handle
        self.gate = InputEpochGate(context, owned_handle)
        self.owner_check = owner_check
        self.proof = ObserverStopProof(True, True, True)
        self.stops = 0
    def start(self):
        if self.owner_check(self.context, self.owned_handle) is not True:
            self.gate.fail('fake_owner_invalid')
        else:
            self.gate.bind()
            self.gate.foreground(True, neutral=True)
        return self.status()
    def status(self):
        return self.gate.status()
    def output_ready(self):
        return self.gate.can_observe()
    def stop(self):
        self.stops += 1
        self.gate.stop()
        return self.proof


class FakeAPI:
    def __init__(self):
        self.hwnd = 10
        self.pid = 11
        self.is_neutral = True
        self.callback = None
        self.calls = []
        self.fail_install = self.fail_unhook = self.fail_pump = False
        self.remove_allowed = threading.Event()
        self.neutral_during = None
    def install(self, callback):
        self.calls.append(('install', threading.get_ident()))
        if self.fail_install:
            raise OSError('fake_install')
        self.callback = callback
        return 123
    def unhook(self, hook):
        self.calls.append(('unhook', threading.get_ident()))
        if self.fail_unhook and not self.remove_allowed.is_set():
            raise OSError('fake_unhook')
    def foreground(self):
        self.calls.append(('foreground', threading.get_ident()))
        return self.hwnd
    def window_pid(self, hwnd):
        self.calls.append(('pid', threading.get_ident()))
        return self.pid
    def neutral(self):
        if self.neutral_during:
            self.neutral_during()
        return self.is_neutral
    def key(self, value):
        self.calls.append(('key', value))
        return value
    def call_next(self, code, message, value):
        self.calls.append(('next', code, message, value))
        return 73
    def pump(self):
        if self.fail_pump:
            raise OSError('fake_pump')


def wait_for(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('fake_condition_timeout')
        threading.Event().wait(.002)
