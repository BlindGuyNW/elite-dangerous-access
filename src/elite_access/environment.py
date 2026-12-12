"""Read the installed build and user bindings without changing them."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def vdf_value(text: str, key: str) -> str | None:
    found = re.search(r'"' + re.escape(key) + r'"\s*"([^"\r\n]*)"', text)
    return found.group(1).replace('\\\\', '\\') if found else None


def steam_libraries() -> list[Path]:
    roots = [Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Steam']
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                roots.insert(0, Path(winreg.QueryValueEx(key, 'SteamPath')[0]))
        except OSError:
            pass
    libraries: list[Path] = []
    for root in roots:
        if root not in libraries:
            libraries.append(root)
        metadata = root / 'steamapps' / 'libraryfolders.vdf'
        if metadata.is_file():
            for value in re.findall(r'"path"\s*"([^"\r\n]*)"', metadata.read_text(encoding='utf-8-sig')):
                path = Path(value.replace('\\\\', '\\'))
                if path not in libraries:
                    libraries.append(path)
    return libraries


def discover_install(explicit_root: str | None = None) -> dict:
    candidates: list[tuple[Path, str | None]] = []
    if explicit_root:
        candidates.append((Path(explicit_root).resolve(), None))
    else:
        for library in steam_libraries():
            manifest = library / 'steamapps' / 'appmanifest_359320.acf'
            if not manifest.is_file():
                continue
            text = manifest.read_text(encoding='utf-8-sig')
            install_dir = vdf_value(text, 'installdir')
            if install_dir and Path(install_dir).name == install_dir:
                candidates.append((library / 'steamapps' / 'common' / install_dir, vdf_value(text, 'buildid')))
    found = []
    for root, steam_build in candidates:
        product = root / 'Products' / 'elite-dangerous-odyssey-64'
        exe = product / 'EliteDangerous64.exe'
        if exe.is_file():
            found.append({'install_root': str(root.resolve()), 'product_root': str(product.resolve()),
                          'executable': str(exe.resolve()), 'launcher': str((root / 'EDLaunch.exe').resolve()),
                          'build_id': sha256(exe), 'steam_build_id': steam_build,
                          'executable_bytes': exe.stat().st_size,
                          'present_additions': [p.name for p in (product / 'd3d11.dll', product / 'd3d11_system.dll') if p.exists()],
                          'owned_content': 'unknown; product folder does not establish entitlement'})
    unique = {item['executable'].casefold(): item for item in found}
    if len(unique) != 1:
        raise RuntimeError(f'현재 Live 설치를 하나로 식별해야 합니다. 후보 수: {len(unique)}')
    return next(iter(unique.values()))


def bindings_directory() -> Path:
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))) / 'Frontier Developments' / 'Elite Dangerous' / 'Options' / 'Bindings'


def read_bindings(directory: Path | None = None, install_root: Path | None = None) -> dict:
    directory = directory or bindings_directory()
    # Live generation 4 has an explicit preset selector; do not prefer a stale
    # Legacy StartPreset.start merely because both files exist.
    selector = directory / 'StartPreset.4.start'
    preset_file = selector if selector.is_file() else directory / 'StartPreset.start'
    contexts = ('general', 'ship', 'srv', 'on_foot')
    empty = {context: {} for context in contexts}
    if not preset_file.is_file():
        return {'confirmed': False, 'reason': 'StartPreset selector missing', 'presets': [],
                'actions': {}, 'actions_by_context': empty, 'files': [], 'unresolved_presets': []}
    selector_bytes = preset_file.read_bytes()
    # Interior empty lines have positional meaning; dropping them shifts the
    # following contexts onto the wrong controls.
    presets = [line.strip() for line in selector_bytes.decode('utf-8-sig').splitlines()]
    while presets and not presets[-1]:
        presets.pop()
    if len(presets) not in (1, 4) or any(not preset for preset in presets):
        return {'confirmed': False, 'reason': 'Expected one or four nonempty preset slots',
                'presets': presets, 'actions': {}, 'actions_by_context': empty, 'files': [],
                'unresolved_presets': presets}
    selected = dict(zip(contexts, presets if len(presets) == 4 else presets * 4))
    actions_by_preset: dict[str, dict[str, list[dict]]] = {}
    files = []
    missing = []
    errors = {}
    for preset in dict.fromkeys(presets):
        if not re.fullmatch(r'[\w .-]+', preset) or preset in ('.', '..'):
            missing.append(preset)
            continue
        matches = sorted(directory.glob(preset + '.*.binds'))
        if preset_file.name == 'StartPreset.4.start':
            matches = [path for path in matches if re.fullmatch(re.escape(preset) + r'\.4\.\d+\.binds', path.name)]
        local_unversioned = directory / (preset + '.binds')
        if not matches and local_unversioned.is_file():
            matches = [local_unversioned]
        if not matches and install_root:
            default = install_root / 'Products' / 'elite-dangerous-odyssey-64' / 'ControlSchemes'
            candidate = default / (preset + '.binds')
            matches = [candidate] if candidate.is_file() else []
        # Never silently select one of several binding generations.
        if len(matches) != 1:
            missing.append(preset)
            continue
        file = matches[0]
        try:
            content = file.read_bytes()
            tree = ET.fromstring(content)
            if tree.get('PresetName') not in (None, preset):
                raise ValueError('XML PresetName differs from the selected preset')
            if preset_file.name == 'StartPreset.4.start' and tree.get('MajorVersion') not in (None, '4'):
                raise ValueError('Selected Live preset has a different major version')
        except (OSError, ET.ParseError, ValueError) as error:
            missing.append(preset)
            errors[preset] = str(error)
            continue
        files.append({'path': str(file.resolve()), 'sha256': hashlib.sha256(content).hexdigest(), 'preset': preset})
        actions: dict[str, list[dict]] = {}
        for action in tree:
            entries = []
            for tag in ('Primary', 'Secondary'):
                key = action.find(tag)
                if key is not None and key.get('Device') == 'Keyboard' and key.get('Key', '') not in ('', '{NoDevice}'):
                    modifiers = key.findall('Modifier')
                    if any(m.get('Device') != 'Keyboard' or not m.get('Key') for m in modifiers):
                        continue
                    entries.append({'key': key.get('Key'), 'modifiers': [m.get('Key') for m in modifiers],
                                    'preset': preset, 'binding_slot': tag.lower()})
            if entries:
                actions[action.tag] = entries
        actions_by_preset[preset] = actions
    actions_by_context = {context: actions_by_preset.get(preset, {}) for context, preset in selected.items()}
    return {'confirmed': bool(files) and not missing, 'presets': presets, 'files': files,
            'preset_file': str(preset_file.resolve()), 'preset_file_sha256': hashlib.sha256(selector_bytes).hexdigest(),
            'preset_by_context': selected, 'unresolved_presets': missing, 'errors': errors,
            'actions': actions_by_context['general'], 'actions_by_context': actions_by_context}


def bindings_unchanged(bindings: dict) -> bool:
    """Check the exact selector and files that supplied a keyboard action."""
    if not bindings.get('confirmed') or not bindings.get('preset_file'):
        return False
    try:
        if sha256(Path(bindings['preset_file'])) != bindings['preset_file_sha256']:
            return False
        return all(sha256(Path(file['path'])) == file['sha256'] for file in bindings['files'])
    except (OSError, KeyError, ValueError):
        return False


def journal_directory() -> Path:
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        class GUID(ctypes.Structure):
            _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD), ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]
        guid = GUID(0x4C5C32FF, 0xBB9D, 0x43B0, (ctypes.c_ubyte * 8)(0xB5,0xB4,0x2D,0x72,0xE5,0x4E,0xAA,0xA4))
        path = ctypes.c_wchar_p()
        shell = ctypes.windll.shell32
        shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        if shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) == 0:
            try:
                root = Path(path.value)
            finally:
                ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(path, ctypes.c_void_p))
            return root / 'Frontier Developments' / 'Elite Dangerous'
    return Path.home() / 'Saved Games' / 'Frontier Developments' / 'Elite Dangerous'
