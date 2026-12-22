"""Navigation tab (LocationRow) states the game shows only as icons and colours."""
from __future__ import annotations

from native.menu_discovery import DiscoveryPacket
from native.scaleform._i18n import _pick
from native.scaleform.memory import _read_dynamic_object_strings
from native.scaleform.models import UISessionCache

# LocationRow._data.type is an icon number. Build b1e9c86c picks it from the location type in the
# function at RVA 0x4700370. Its case order matches the $TDType_* names chosen at RVA 0x2b0a0xx.
# Left out on purpose: 5 and 13 cover several kinds of place, 0, 29 and 48 are star systems (their
# distance is in Ly), and 21, 23 and 24 are places whose row name already says what they are.
_LOCATION_TYPES: dict[int, tuple[str, str]] = {
    1: ('항성', 'star'),
    2: ('행성 또는 위성', 'planet or moon'),
    3: ('소행성 벨트', 'asteroid belt'),
    7: ('전초기지', 'outpost'),
    8: ('정착지', 'settlement'),
    9: ('행성 항구', 'planetary port'),
    12: ('엔지니어 기지', 'engineer base'),
    14: ('소행성 기지', 'asteroid base'),
    15: ('메가쉽 스테이션', 'megaship station'),
    18: ('버널 스피어 스테이션', 'Bernal sphere station'),
    19: ('오닐 스테이션', "O'Neill station"),
    20: ('코리올리 스테이션', 'Coriolis station'),
    22: ('관광 비컨', 'tourist beacon'),
    26: ('메가쉽', 'megaship'),
    27: ('시설', 'installation'),
    28: ('착륙 가능한 행성 또는 위성', 'landable planet or moon'),
    32: ('함대 항공모함', 'fleet carrier'),
    44: ('함대 항공모함', 'fleet carrier'),
    46: ('정착지', 'settlement'),
    47: ('정착지', 'settlement'),
    49: ('비행대대 항공모함', 'squadron carrier'),
    50: ('비행대대 항공모함', 'squadron carrier'),
    51: ('도데카헤드론 스테이션', 'dodecahedron station'),
}


def _peek_navigation_row(
    graph: DiscoveryPacket, obj: dict, texts: tuple[str, ...], cache: UISessionCache | None,
) -> tuple[tuple[str, ...], bool | None]:
    """Return the row texts with type and mission cues, and True when it is the locked destination."""
    data = _read_dynamic_object_strings(
        graph, obj, '_data', ('isTargetLocation', 'isMissionObjective', 'type'), cache, scalars=True,
    )
    if texts:
        kind = data.get('type')
        names = _LOCATION_TYPES.get(kind) if type(kind) is int else None
        label = _pick(*names) if names else None
        if label and label.casefold() not in texts[0].casefold():
            texts = (texts[0], label, *texts[1:])
        if data.get('isMissionObjective') is True:
            texts = (*texts, _pick('임무 목표', 'mission objective'))
    # LocationRow never sets _toggled, so the locked destination has to come from the row data.
    return texts, (True if data.get('isTargetLocation') is True else None)
