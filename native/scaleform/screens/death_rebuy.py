"""DeathInsuranceMenu2App rebuy charges, loan, vessel info, and permanent-loss risk reader."""
from __future__ import annotations

import re

from native.menu_discovery import DiscoveryPacket
from native.scaleform._i18n import _pick
from native.scaleform.dom import (
    _find_ancestor,
    _merge_desc,
    _read_ref_or_child_all_texts,
    _read_ref_or_child_node,
    _read_ref_or_child_text,
    _safe_from_display,
)
from native.scaleform.focus_format import _clean_text_token
from native.scaleform.memory import _read_field_fast, _read_string_field_fast
from native.scaleform.models import UISessionCache


_REBUY_PERMANENT_LOSS_RE = re.compile(
    r'\b(?:'
    r'free\s+sidewinder|'
    r'starter\s+sidewinder|'
    r'loan\s+sidewinder|'
    r'sidewinder\s+option|'
    r'declare\s+bankruptcy|'
    r'bankrupt(?:cy)?|'
    r'sell\s+(?:stored\s+)?(?:ship|vessel)|'
    r'cannot\s+(?:afford|redeploy)|'
    r'insufficient\s+(?:funds|credits)|'
    r'not\s+enough\s+credits|'
    r'permanently\s+los[et]|'
    r'lose\s+(?:your\s+)?(?:current\s+)?ship|'
    r'ship\s+(?:will\s+be\s+)?lost'
    r')\b',
    re.IGNORECASE,
)
_REBUY_SIDEWINDER_RE = re.compile(r'\bsidewinder\b', re.IGNORECASE)
_REBUY_FREE_PRICE_RE = re.compile(r'\b(?:free|0\s*cr)\b', re.IGNORECASE)


def _read_death_info_box(
    graph: DiscoveryPacket,
    parent_obj: dict | None,
    parent_node: dict | None,
    field_name: str,
    cache: UISessionCache | None,
) -> str | None:
    """Read text from a visible DeathInsuranceMenu2App InformationBox (_labelField / labelFieldContainer)."""
    box_obj, box_node = _read_ref_or_child_node(graph, parent_obj, parent_node, field_name, cache, max_depth=3)
    if box_obj is None and box_node is None:
        return None
    if box_obj is not None and box_obj.get('own_visible') is False:
        return None
    if box_node is not None and box_node.get('own_visible') is False:
        return None
    for sub in ('_labelField', 'labelFieldContainer', 'labelField'):
        txt = _read_ref_or_child_text(graph, box_obj, box_node, sub, cache, max_depth=2)
        if txt:
            return txt
    txts, desc = _read_ref_or_child_all_texts(graph, parent_obj, parent_node, field_name, cache, max_depth=3, max_nodes=16)
    parts = [t for t in txts if t]
    if desc and desc not in parts:
        parts.append(desc)
    return ' '.join(parts) if parts else None


def _read_death_vessel_info(
    graph: DiscoveryPacket,
    parent_obj: dict | None,
    parent_node: dict | None,
    cache: UISessionCache | None,
) -> list[str]:
    """Read ship title/subtitle/location from a visible VesselInformation component."""
    v_obj, v_node = _read_ref_or_child_node(graph, parent_obj, parent_node, 'vesselInformation', cache, max_depth=3)
    if v_obj is None and v_node is None:
        return []
    if (v_obj is not None and v_obj.get('own_visible') is False) or (v_node is not None and v_node.get('own_visible') is False):
        return []
    parts: list[str] = []
    for flds in (
        ('_titleLabelField', 'titleContainer'),
        ('_subtitleLabelField', 'subtitleContainer'),
        ('_locationTitleLabelField', 'locationTitleContainer'),
        ('_locationLabelField', 'locationContainer'),
    ):
        for fld in flds:
            val = _read_ref_or_child_text(graph, v_obj, v_node, fld, cache, max_depth=2)
            if val and val not in parts:
                parts.append(val)
                break
    return parts


def _read_death_charges_table(
    graph: DiscoveryPacket,
    parent_obj: dict | None,
    parent_node: dict | None,
    cache: UISessionCache | None,
) -> tuple[list[str], list[str], str | None]:
    """Read DeathInsuranceMenu2App ChargesTable -> (summary_parts, warning_texts, bankruptcy_text)."""
    ct_obj, ct_node = _read_ref_or_child_node(graph, parent_obj, parent_node, 'chargesTable', cache, max_depth=3)
    if ct_obj is None and ct_node is None:
        return [], [], None
    if (ct_obj is not None and ct_obj.get('own_visible') is False) or (ct_node is not None and ct_node.get('own_visible') is False):
        return [], [], None
    parts: list[str] = []
    warnings: list[str] = []
    bankruptcy_text: str | None = None

    for fld in ('totalToPay', 'projectedBalance', 'remainingBalance'):
        txts, desc = _read_ref_or_child_all_texts(
            graph, ct_obj, ct_node, fld, cache, max_depth=3, max_nodes=16, structured=True,
        )
        line_tokens = [t for t in txts if t]
        if desc and desc not in line_tokens:
            line_tokens.append(desc)
        if line_tokens:
            joined = ': '.join(line_tokens) if len(line_tokens) == 2 else ' '.join(line_tokens)
            if joined not in parts:
                parts.append(joined)

    for box_fld in ('bankruptcyBox', 'warningBox', 'insuranceBox', 'bundleBox'):
        txt = _read_death_info_box(graph, ct_obj, ct_node, box_fld, cache)
        if not txt:
            continue
        if txt not in parts:
            parts.append(txt)
        if box_fld == 'bankruptcyBox':
            bankruptcy_text = txt
            if txt not in warnings:
                warnings.append(txt)
        elif box_fld == 'warningBox':
            if txt not in warnings:
                warnings.append(txt)

    return parts, warnings, bankruptcy_text


def _read_death_loan_component(
    graph: DiscoveryPacket,
    parent_obj: dict | None,
    parent_node: dict | None,
    cache: UISessionCache | None,
) -> list[str]:
    """Read FinancePanel LoanComponent (_titleText / _percentText)."""
    lc_obj, lc_node = _read_ref_or_child_node(graph, parent_obj, parent_node, 'loanComp', cache, max_depth=3)
    if lc_obj is None and lc_node is None:
        return []
    if (lc_obj is not None and lc_obj.get('own_visible') is False) or (lc_node is not None and lc_node.get('own_visible') is False):
        return []
    parts: list[str] = []
    for flds in (('_titleText', 'titleContainer'), ('_percentText', 'percentContainer')):
        for fld in flds:
            val = None
            if lc_obj is not None and fld.startswith('_'):
                val = _clean_text_token(_read_string_field_fast(graph, lc_obj, fld, cache))
            if not val:
                val = _read_ref_or_child_text(graph, lc_obj, lc_node, fld, cache, max_depth=2)
            if val and val not in parts:
                parts.append(val)
                break
    return parts


def _detect_rebuy_permanent_loss_risk(
    *,
    focused_texts: tuple[str, ...],
    warning_texts: list[str],
    bankruptcy_text: str | None,
    popup_texts: list[str],
    in_sell_ship_popup: bool,
    footer_is_bankruptcy: bool,
    focused_extra_warnings: list[str],
) -> bool:
    """Return True when DeathInsuranceMenu2App state indicates permanent current-ship loss risk."""
    if in_sell_ship_popup or bool(bankruptcy_text) or footer_is_bankruptcy:
        return True
    focused_joined = ' '.join(t for t in focused_texts if t)
    if focused_joined and _REBUY_SIDEWINDER_RE.search(focused_joined) and _REBUY_FREE_PRICE_RE.search(focused_joined):
        return True
    popup_joined = ' '.join(t for t in popup_texts if t)
    if popup_joined and _REBUY_SIDEWINDER_RE.search(popup_joined) and _REBUY_FREE_PRICE_RE.search(popup_joined):
        return True
    for blob in (*focused_texts, *focused_extra_warnings, *warning_texts, *popup_texts):
        if blob and _REBUY_PERMANENT_LOSS_RE.search(blob):
            return True
    return False


def _peek_death_insurance_context(
    graph: DiscoveryPacket,
    node: dict,
    short_cls: str,
    ancestors: tuple[tuple[dict, str | None], ...],
    section_label: str | None,
    popup_label: str | None,
    texts: tuple[str, ...],
    description: str | None,
    cache: UISessionCache | None,
) -> tuple[str | None, str | None, tuple[str, ...], str | None]:
    """Extract DeathInsuranceMenu2App rebuy/loan/report/popup context with permanent-ship-loss guard."""
    content = _find_ancestor(ancestors, classes=('Content',))
    if content is None and ancestors:
        content = ancestors[0]
    c_node = content[0] if content is not None else None
    c_obj = _safe_from_display(graph, c_node) if c_node is not None else None

    merged = list(texts)
    dparts: list[str] = []
    warning_texts: list[str] = []
    popup_texts: list[str] = []
    focused_extra_warnings: list[str] = []
    bankruptcy_text: str | None = None
    in_sell_ship_popup = False
    footer_is_bankruptcy = False

    def _add_desc(val: str | None) -> None:
        if val and val not in merged and val not in dparts:
            dparts.append(val)

    # Check Header title/balance if available on Content.
    if c_node is not None or c_obj is not None:
        hdr_obj, hdr_node = _read_ref_or_child_node(graph, c_obj, c_node, 'header', cache, max_depth=2)
        if hdr_obj is not None or hdr_node is not None:
            if not section_label:
                htitle = _read_ref_or_child_text(graph, hdr_obj, hdr_node, 'panelTitleLabelContainer', cache, max_depth=2)
                if htitle:
                    section_label = htitle
        ftr_obj, ftr_node = _read_ref_or_child_node(graph, c_obj, c_node, 'footer', cache, max_depth=2)
        if ftr_obj is not None:
            if _read_field_fast(graph, ftr_obj, '_isBankruptcy', 'boolean', cache) is True:
                footer_is_bankruptcy = True

    # Focused ImageOptionButton / FinanceOptionButton extra fields (price, warning, disabled reason).
    node_obj = _safe_from_display(graph, node)
    if node_obj is not None and short_cls in ('ImageOptionButton', 'FinanceOptionButton', 'PanelButtonLarge', 'PanelButtonSmall'):
        for sfld in ('_title', '_buttonLabel', '_shipName', '_moduleName'):
            sv = _clean_text_token(_read_string_field_fast(graph, node_obj, sfld, cache))
            if sv and sv not in merged:
                merged.append(sv)
        for pfld in ('_priceTitle', '_price', '_costLabel', '_cost', '_location'):
            pv = _clean_text_token(_read_string_field_fast(graph, node_obj, pfld, cache))
            if pv:
                _add_desc(pv)
        for wfld in ('_warning', '_disabledReason'):
            wv = _clean_text_token(_read_string_field_fast(graph, node_obj, wfld, cache))
            if wv:
                focused_extra_warnings.append(wv)
                _add_desc(wv)
        if short_cls == 'ImageOptionButton':
            wtxt = _read_ref_or_child_text(graph, node_obj, node, 'warningText', cache, max_depth=3)
            if wtxt:
                focused_extra_warnings.append(wtxt)
                _add_desc(wtxt)

    # 1. RedeployPopup (highest priority when focused inside or visible on Content)
    rp_anc = _find_ancestor(ancestors, classes=('RedeployPopup',), names=('redeployPopup',))
    if rp_anc is not None:
        rp_node, _ = rp_anc
        rp_obj = _safe_from_display(graph, rp_node)
    elif c_obj is not None or c_node is not None:
        rp_obj, rp_node = _read_ref_or_child_node(graph, c_obj, c_node, 'redeployPopup', cache, max_depth=2)
        if (rp_obj is not None and rp_obj.get('own_visible') is False) or (rp_node is not None and rp_node.get('own_visible') is False):
            rp_obj, rp_node = None, None
    else:
        rp_obj, rp_node = None, None

    if rp_anc is not None or (rp_obj is not None and rp_obj.get('own_visible') is True) or (rp_node is not None and rp_node.get('own_visible') is True):
        rp_title = (
            (_clean_text_token(_read_string_field_fast(graph, rp_obj, '_title', cache)) if rp_obj is not None else None)
            or _read_ref_or_child_text(graph, rp_obj, rp_node, '_title', cache, max_depth=2)
            or _read_ref_or_child_text(graph, rp_obj, rp_node, 'popUpTitleContainer', cache, max_depth=2)
        )
        if rp_title:
            popup_label = rp_title
            popup_texts.append(rp_title)
        for vtok in _read_death_vessel_info(graph, rp_obj, rp_node, cache):
            popup_texts.append(vtok)
            _add_desc(vtok)
        for pair in (('_credits', 'creditsContainer'), ('_balance', 'balanceContainer')):
            for cfld in pair:
                cv = (
                    (_clean_text_token(_read_string_field_fast(graph, rp_obj, cfld, cache)) if (rp_obj is not None and cfld.startswith('_')) else None)
                    or _read_ref_or_child_text(graph, rp_obj, rp_node, cfld, cache, max_depth=2)
                )
                if cv:
                    popup_texts.append(cv)
                    _add_desc(cv)
                    break
        ct_parts, ct_warns, ct_bk = _read_death_charges_table(graph, rp_obj, rp_node, cache)
        for tok in ct_parts:
            popup_texts.append(tok)
            _add_desc(tok)
        warning_texts.extend(ct_warns)
        if ct_bk:
            bankruptcy_text = ct_bk

    # 2. SellShipPopup (always a permanent ship loss confirmation)
    sp_anc = _find_ancestor(ancestors, classes=('SellShipPopup',), names=('sellPopUp',))
    if sp_anc is not None:
        in_sell_ship_popup = True
        sp_node, _ = sp_anc
        sp_obj = _safe_from_display(graph, sp_node)
        sp_title = (
            (_clean_text_token(_read_string_field_fast(graph, sp_obj, '_title', cache)) if sp_obj is not None else None)
            or _read_ref_or_child_text(graph, sp_obj, sp_node, 'popUpTitleContainer', cache, max_depth=2)
        )
        if sp_title:
            popup_label = sp_title
            popup_texts.append(sp_title)
        for vtok in _read_death_vessel_info(graph, sp_obj, sp_node, cache):
            _add_desc(vtok)
        for pair in (('_valueName', 'valueNameContainer'), ('_valueAmount', 'valueAmountContainer'), ('_credits', 'creditsContainer'), ('_balance', 'balanceContainer')):
            for sfld in pair:
                sv = (
                    (_clean_text_token(_read_string_field_fast(graph, sp_obj, sfld, cache)) if (sp_obj is not None and sfld.startswith('_')) else None)
                    or _read_ref_or_child_text(graph, sp_obj, sp_node, sfld, cache, max_depth=2)
                )
                if sv:
                    _add_desc(sv)
                    break

    # 3. FinancePanel (LoanComponent + balances)
    fp_anc = _find_ancestor(ancestors, classes=('FinancePanel',), names=('financePanel',))
    if fp_anc is not None:
        fp_node, _ = fp_anc
        fp_obj = _safe_from_display(graph, fp_node)
        for ltok in _read_death_loan_component(graph, fp_obj, fp_node, cache):
            _add_desc(ltok)
        fl_obj, fl_node = _read_ref_or_child_node(graph, fp_obj, fp_node, 'financialList', cache, max_depth=2)
        if fl_obj is not None or fl_node is not None:
            for ltok in _read_death_loan_component(graph, fl_obj, fl_node, cache):
                _add_desc(ltok)
            for ffld in ('pageTitle', 'loanDesc', 'carrierBalanceLabel'):
                _add_desc(_read_ref_or_child_text(graph, fl_obj, fl_node, ffld, cache, max_depth=2))
        for ffld in ('loanLabel', 'loanInformation', 'totalToPay', 'remainingBalance'):
            ftxts, fdesc = _read_ref_or_child_all_texts(graph, fp_obj, fp_node, ffld, cache, max_depth=3, max_nodes=16, structured=True)
            ftokens = [t for t in ftxts if t]
            if fdesc and fdesc not in ftokens:
                ftokens.append(fdesc)
            if ftokens:
                _add_desc(': '.join(ftokens) if len(ftokens) == 2 else ' '.join(ftokens))

    # 4. ReportPanel (BlackBoxContent cause of death + VesselInformation + infoTable)
    rep_anc = _find_ancestor(ancestors, classes=('ReportPanel',), names=('reportPanel',))
    if rep_anc is not None:
        rep_node, _ = rep_anc
        rep_obj = _safe_from_display(graph, rep_node)
        for vtok in _read_death_vessel_info(graph, rep_obj, rep_node, cache):
            _add_desc(vtok)
        bb_obj, bb_node = _read_ref_or_child_node(graph, rep_obj, rep_node, 'blackBox', cache, max_depth=2)
        if bb_obj is not None or bb_node is not None:
            bb_txts, bb_desc = _read_ref_or_child_all_texts(graph, rep_obj, rep_node, 'blackBox', cache, max_depth=4, max_nodes=48, structured=True)
            for tok in bb_txts[:6]:
                _add_desc(tok)
            if bb_desc:
                _add_desc(bb_desc)
        it_txts, it_desc = _read_ref_or_child_all_texts(graph, rep_obj, rep_node, 'infoTable', cache, max_depth=3, max_nodes=32, structured=True)
        for tok in it_txts[:6]:
            _add_desc(tok)
        if it_desc:
            _add_desc(it_desc)

    # 5. Dashboard / SpaceLegsDashboard (ChargesTable + warningBox + infoTable)
    dash_anc = _find_ancestor(ancestors, classes=('Dashboard', 'SpaceLegsDashboard'), names=('dashboard', 'spaceLegsDashboard'))
    if dash_anc is not None:
        dash_node, _ = dash_anc
        dash_obj = _safe_from_display(graph, dash_node)
        ct_parts, ct_warns, ct_bk = _read_death_charges_table(graph, dash_obj, dash_node, cache)
        for tok in ct_parts:
            _add_desc(tok)
        warning_texts.extend(ct_warns)
        if ct_bk:
            bankruptcy_text = ct_bk
        sl_warn = _read_death_info_box(graph, dash_obj, dash_node, 'warningBox', cache)
        if sl_warn:
            warning_texts.append(sl_warn)
            _add_desc(sl_warn)

    # 6. ChoosePanel (datapane context alongside focused ship option)
    cp_anc = _find_ancestor(ancestors, classes=('ChoosePanel',), names=('choosePanel',))
    if cp_anc is not None:
        cp_node, _ = cp_anc
        cp_obj = _safe_from_display(graph, cp_node)
        dp_txts, dp_desc = _read_ref_or_child_all_texts(graph, cp_obj, cp_node, 'datapane', cache, max_depth=3, max_nodes=32, structured=True)
        for tok in dp_txts[:6]:
            _add_desc(tok)
        if dp_desc:
            _add_desc(dp_desc)

    # Critical safety guard: prepend bilingual permanent-ship-loss warning while keeping verbatim game labels.
    if _detect_rebuy_permanent_loss_risk(
        focused_texts=tuple(merged),
        warning_texts=warning_texts,
        bankruptcy_text=bankruptcy_text,
        popup_texts=popup_texts,
        in_sell_ship_popup=in_sell_ship_popup,
        footer_is_bankruptcy=footer_is_bankruptcy,
        focused_extra_warnings=focused_extra_warnings,
    ):
        loss_warning = _pick('경고: 기존 함선 영구 손실 위험', 'Warning: permanent loss of current ship')
        if loss_warning not in merged:
            merged.insert(0, loss_warning)

    return section_label, popup_label, tuple(merged), _merge_desc(description, dparts[:12])
