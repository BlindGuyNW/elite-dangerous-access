"""Typed DataStore view builder for Outfitting (/outfitting)."""
from __future__ import annotations

from typing import Any

from .views import (
    OutfittingCategoryView,
    OutfittingComparisonStatView,
    OutfittingGroupView,
    OutfittingItemView,
    OutfittingRootView,
    OutfittingSlotView,
    OutfittingStatView,
    _safe_int,
)


class OutfittingViewBuilderMixin:
    def build_outfitting_view(
        self,
        session,
        game: dict[str, Any],
        raw_outfitting: dict[str, Any],
        *,
        slot_items_lookup: dict[tuple[int, int], dict[str, Any]] | None = None,
    ) -> OutfittingRootView:
        """Transform raw ``/outfitting`` DataStore tree (Depth 2-4) + localisation into typed view."""
        tr = lambda v: self.translate(session, game, v)

        ship_name = tr(raw_outfitting.get('loadoutName')) or tr(raw_outfitting.get('loadoutClass'))
        credits_balance = _safe_int(raw_outfitting.get('creditsBalance'))
        insurance_cost = _safe_int(raw_outfitting.get('insuranceCost'))
        stored_count = _safe_int(raw_outfitting.get('storedModulesCount'))
        max_stored = _safe_int(raw_outfitting.get('maxStoredModules'))
        ship_is_hot = bool(raw_outfitting.get('shipIsHot', False))

        loadout = raw_outfitting.get('loadout') if isinstance(raw_outfitting.get('loadout'), dict) else {}
        invalid_reason = tr(loadout.get('subSlotsInvalidReason1')) or tr(loadout.get('subSlotsInvalidDescription1'))

        groups_out: list[OutfittingGroupView] = []
        raw_groups = raw_outfitting.get('groups')
        if isinstance(raw_groups, dict):
            for key, g in raw_groups.items():
                if not isinstance(g, dict):
                    continue
                groups_out.append(OutfittingGroupView(
                    group_id=_safe_int(g.get('groupId'), _safe_int(key)),
                    display_index=_safe_int(g.get('displayIndex'), _safe_int(g.get('index'))),
                    label=tr(g.get('label')),
                    description=tr(g.get('description')),
                    stored_count=_safe_int(g.get('storedModulesCount')),
                    credits_available_count=_safe_int(g.get('balanceAvailableCount')),
                    arx_available_count=_safe_int(g.get('mercCoinsAvailableCount')),
                    enabled=bool(g.get('enabled', True)),
                    visible=bool(g.get('visible', True)),
                    has_modified_items=bool(g.get('hasModifiedItems', False)),
                ))
        groups_out.sort(key=lambda g: (g.display_index, g.group_id))

        # Depth 2-3: categories
        cats_out: list[OutfittingCategoryView] = []
        raw_cats = raw_outfitting.get('categories')
        if isinstance(raw_cats, dict):
            for ckey, c in raw_cats.items():
                if not isinstance(c, dict):
                    continue
                lbl = tr(c.get('label') or c.get('name'))
                if lbl or 'categoryID' in c or 'categoryId' in c:
                    cats_out.append(OutfittingCategoryView(
                        category_id=_safe_int(c.get('categoryID') or c.get('categoryId'), _safe_int(ckey)),
                        group_id=_safe_int(c.get('groupId')),
                        label=lbl,
                        available_count=_safe_int(c.get('balanceAvailableCount') or c.get('availableCount')),
                        stored_count=_safe_int(c.get('storedModulesCount')),
                        enabled=bool(c.get('enabled', True)),
                    ))
        cats_out.sort(key=lambda c: (c.group_id, c.category_id))

        items_by_cat: dict[int, tuple[OutfittingItemView, ...]] = {}
        raw_items = raw_outfitting.get('items')
        if isinstance(raw_items, dict):
            for cat_key, cat_dict in raw_items.items():
                if not isinstance(cat_dict, dict):
                    continue
                cat_id = _safe_int(cat_key)
                cat_items: list[OutfittingItemView] = []
                for item_key, it in cat_dict.items():
                    if not isinstance(it, dict):
                        continue
                    avail = _safe_int(it.get('availableItemSlotCount'))
                    empty = _safe_int(it.get('emptyItemSlotCount'))
                    disallowed = tr(it.get('purchaseDisallowedText'))
                    is_equipped = bool(it.get('isEquipped', False))
                    compatible = (avail > 0 or is_equipped) and not disallowed
                    raw_mass = it.get('mass')
                    mass_val = float(raw_mass) if isinstance(raw_mass, (int, float)) and not isinstance(raw_mass, bool) else None
                    cat_items.append(OutfittingItemView(
                        item_id=_safe_int(it.get('itemId'), _safe_int(item_key)),
                        category_id=_safe_int(it.get('categoryID'), cat_id),
                        group_id=_safe_int(it.get('groupId')),
                        name=tr(it.get('longName')) or tr(it.get('vehicleName')),
                        module_size=_safe_int(it.get('moduleSize')),
                        module_class=tr(it.get('moduleClass')),
                        base_price=_safe_int(it.get('basePrice')),
                        mass=mass_val,
                        available_slot_count=avail,
                        empty_slot_count=empty,
                        is_equipped=is_equipped,
                        is_stored=bool(it.get('isStored', False)),
                        is_hot=bool(it.get('isHot', False)),
                        is_modified=bool(it.get('isModified', False)),
                        purchase_disallowed_reason=disallowed,
                        compatible=compatible,
                    ))
                cat_items.sort(key=lambda x: (x.module_size, x.base_price, x.item_id))
                items_by_cat[cat_id] = tuple(cat_items)

        # Depth 2-3: equipped ship slots (live /outfitting/loadout keyed by moduleSlotId, plus legacy itemSlots fallback)
        slots_out: list[OutfittingSlotView] = []
        raw_slots = raw_outfitting.get('itemSlots') or loadout.get('itemSlots')
        if isinstance(raw_slots, dict):
            for skey, sl in raw_slots.items():
                if not isinstance(sl, dict):
                    continue
                mname = tr(sl.get('longName') or sl.get('moduleName') or sl.get('itemName'))
                slabel = tr(sl.get('slotLabel') or sl.get('label') or skey)
                slot_sz = _safe_int(sl.get('slotSize') or sl.get('moduleSlotSize') or sl.get('moduleSize'))
                mod_sz = _safe_int(sl.get('moduleSize') or sl.get('slotSize'))
                slots_out.append(OutfittingSlotView(
                    slot_id=str(sl.get('slotId') or sl.get('moduleSlotId') or skey),
                    label=slabel,
                    module_name=mname,
                    module_size=mod_sz,
                    module_class=tr(sl.get('moduleClass')),
                    is_empty=bool(sl.get('isEmpty', not bool(mname))),
                    is_modified=bool(sl.get('isModified', False)),
                    is_hot=bool(sl.get('isHot', False)),
                    slot_size=slot_sz,
                    slot_index=_safe_int(sl.get('index'), -1),
                    group_id=_safe_int(sl.get('groupId')),
                    enabled=bool(sl.get('enabled', True)),
                    disabled_text=tr(sl.get('disabledText')),
                ))
        elif isinstance(loadout, dict):
            for skey, sl in loadout.items():
                if not isinstance(sl, dict):
                    continue
                if not any(k in sl for k in ('moduleSlotId', 'moduleSlotName', 'hasInstalled', 'moduleSlotSize')):
                    continue
                if all(sl.get(k) is None for k in ('moduleSlotId', 'hasInstalled', 'itemId', 'moduleSlotSize')):
                    continue
                raw_sid = sl.get('moduleSlotId')
                slot_id = str(raw_sid if raw_sid is not None else skey)
                slot_sz = _safe_int(sl.get('moduleSlotSize') or sl.get('slotSize'))
                slot_idx = _safe_int(sl.get('index'), -1)
                grp_id = _safe_int(sl.get('groupId'))
                has_inst = sl.get('hasInstalled')
                cat_id = _safe_int(sl.get('itemCategoryId'), -1)
                raw_iid = _safe_int(sl.get('itemId'), -1)
                valid_iid = 0 <= raw_iid < 0xFFFFFFFF
                raw_item_val = sl.get('item')
                item_dict = (
                    raw_item_val
                    if (isinstance(raw_item_val, dict) and any(v is not None for v in raw_item_val.values()))
                    else None
                )
                if item_dict is None and valid_iid and cat_id >= 0:
                    if isinstance(slot_items_lookup, dict):
                        item_dict = slot_items_lookup.get((cat_id, raw_iid))
                    if item_dict is None and isinstance(raw_items, dict):
                        cat_bucket = raw_items.get(str(cat_id))
                        if isinstance(cat_bucket, dict):
                            cand = cat_bucket.get(str(raw_iid))
                            if isinstance(cand, dict):
                                item_dict = cand
                mname = ''
                mod_sz = 0
                mod_cls = ''
                is_mod = bool(sl.get('isModified', False))
                is_hot = bool(sl.get('isHot', False))
                if isinstance(item_dict, dict):
                    mname = tr(item_dict.get('longName') or item_dict.get('vehicleName') or item_dict.get('name'))
                    mod_sz = _safe_int(item_dict.get('moduleSize'))
                    mod_cls = tr(item_dict.get('moduleClass'))
                    is_mod = is_mod or bool(item_dict.get('isModified', False))
                    is_hot = is_hot or bool(item_dict.get('isHot', False))
                elif valid_iid:
                    mname = tr(sl.get('longName') or sl.get('moduleName') or sl.get('itemName'))
                    mod_sz = _safe_int(sl.get('moduleSize'))
                    mod_cls = tr(sl.get('moduleClass'))
                is_empty = (has_inst is False) or (not valid_iid) or (has_inst is None and not bool(mname))
                slabel = tr(sl.get('moduleSlotName') or sl.get('slotLabel') or sl.get('label') or skey)
                slots_out.append(OutfittingSlotView(
                    slot_id=slot_id,
                    label=slabel,
                    module_name=('' if is_empty else mname),
                    module_size=(0 if is_empty else (mod_sz or slot_sz)),
                    module_class=('' if is_empty else mod_cls),
                    is_empty=is_empty,
                    is_modified=is_mod,
                    is_hot=is_hot,
                    slot_size=slot_sz,
                    slot_index=slot_idx,
                    group_id=grp_id,
                    enabled=bool(sl.get('enabled', True)),
                    disabled_text=tr(sl.get('disabledText')),
                ))
            slots_out.sort(key=lambda s: (s.slot_index if s.slot_index >= 0 else 9999, s.slot_id))

        # Depth 2-3: loadoutStats / loadout_stats
        lstats_out: list[OutfittingStatView] = []
        raw_lstats = raw_outfitting.get('loadoutStats') or raw_outfitting.get('loadout_stats') or loadout.get('stats')
        if isinstance(raw_lstats, dict):
            for st_key, st in raw_lstats.items():
                if isinstance(st, dict):
                    nm = tr(st.get('label') or st.get('name') or st_key)
                    val_s = tr(st.get('valueStr') or st.get('valueText') or st.get('value'))
                    unit_s = tr(st.get('unit'))
                    if nm and val_s:
                        lstats_out.append(OutfittingStatView(name=nm, value_text=val_s, unit_text=unit_s))
                elif st is not None and not isinstance(st, bool):
                    val_s = tr(st)
                    if val_s:
                        lstats_out.append(OutfittingStatView(name=tr(st_key), value_text=val_s))

        # Depth 2-3: itemComparisonStats (before/after comparison when previewing a module)
        cstats_out: list[OutfittingComparisonStatView] = []
        raw_cstats = raw_outfitting.get('itemComparisonStats') or raw_outfitting.get('comparisonStats')
        if isinstance(raw_cstats, dict):
            for ck, cs in raw_cstats.items():
                if not isinstance(cs, dict):
                    continue
                nm = tr(cs.get('label') or cs.get('name') or ck)
                cur_s = tr(cs.get('currentValueStr') or cs.get('currentValue') or cs.get('baseValue'))
                prop_s = tr(cs.get('newValueStr') or cs.get('proposedValue') or cs.get('value'))
                delta_s = tr(cs.get('diffStr') or cs.get('deltaStr') or cs.get('diff'))
                imp_raw = cs.get('isBetter') if 'isBetter' in cs else cs.get('improved')
                improved = bool(imp_raw) if isinstance(imp_raw, bool) else None
                if nm and (delta_s or prop_s):
                    cstats_out.append(OutfittingComparisonStatView(
                        name=nm,
                        current_text=cur_s,
                        proposed_text=prop_s,
                        delta_text=delta_s,
                        improved=improved,
                    ))

        return OutfittingRootView(
            ship_name=ship_name,
            credits_balance=credits_balance,
            insurance_cost=insurance_cost,
            stored_modules_count=stored_count,
            max_stored_modules=max_stored,
            ship_is_hot=ship_is_hot,
            invalid_slot_reason=invalid_reason,
            groups=tuple(groups_out),
            items_by_category=items_by_cat,
            categories=tuple(cats_out),
            item_slots=tuple(slots_out),
            loadout_stats=tuple(lstats_out),
            comparison_stats=tuple(cstats_out),
        )
