"""Read the owned Back button while the retained horizontal panel is current."""
from dataclasses import asdict, replace

from native.current_hmenu_read import PANEL_CLASS, SCENE, _identity, _recheck_structure, _require
from native.current_menu_content import _LIMITATIONS, _Project, _digest, _text
from native.current_menu_probe import number, u64
from native.home_discovery import HomeDiscoveryPacket
from native.late_text_probe import read_late_text_batch
from native.registered_ui_probe import BACK_BUTTON_CLASS, read_horizontal_back


SCOPE = 'supported_horizontal_back'


def _prepare(program, context, graph, named, back, label):
    item = _Project.item(back['focused_candidate'], wanted=BACK_BUTTON_CLASS)
    panel = _Project.item(back['panel'], wanted=PANEL_CLASS)
    source = back['label_source']
    text = {'text': _Project.item(source['text_field'], text=True),
            'path': tuple(map(number, source['display_path_to_root'])),
            'bindings': [(part['via'], _Project.item(part['instance'],
                           text=part['native_text_instance_verified'])) for part in source['named_path']]}
    references = ('back_binding', 'menu_binding', 'button_parent_binding', 'container_parent_binding')
    binding = {
        **{name: program.shared_binding[name] for name in ('focus_manager', 'input_scope', 'conditional_route')},
        'named_focus_owner': _Project.item(graph.describe(named), wanted=BACK_BUTTON_CLASS),
        'focus_display_path': tuple(map(number, back['button_display_path'])),
        'control': item,
        'logical_container': _Project.item(back['logical_container'], wanted='core.components::Container'),
        'card_menu': _Project.item(back['card_menu'], wanted='core.components::HMenu'),
        'card_display_path': tuple(map(number, back['card_display_path'])),
        'label_source': text,
        'back_reference_rows': {name: number(back[name]['row_address']) for name in references},
    }
    screen = {'host': asdict(context), 'module_base': graph.base, 'owner': program.owner,
              'root': program.root, 'scope': SCOPE, 'view': {'panel': panel, 'view_class': PANEL_CLASS}}
    fingerprint = _digest(screen)
    control = {'root': program.root, 'control': item, 'owner': program.owner}
    envelope = {'scope': SCOPE, 'current': binding, 'context_texts': (), 'displayed_value': None,
                'expanded': None, 'numeric_range': (), 'position_scope': None}
    baseline = program.baseline
    content = replace(baseline.content, screen_id='menu:' + fingerprint, control_id='control:' + _digest(control),
                      label=label, position=None, count=None, position_scope=None)
    return replace(baseline, content=content, context_fingerprint=fingerprint, binding_fingerprint=_digest(envelope),
                   scope=SCOPE, context_texts=(), limitations=_LIMITATIONS)


def refresh_hmenu_footer(program, io, context, *, guard, root_readers_changed):
    """Read the named footer and prove the original panel in the open packet."""
    _require(program.baseline.scope == 'supported_help' and program.baseline.content.local_enabled is None
             and io.session is program.session and io.phase == 'discovery', 'footer_source_unverified')
    guard()
    text_start = len(io.saved)
    graph = HomeDiscoveryPacket(io, io.session.module_base)
    view = graph.collect_current_chain(program.chain, defer_text=True)
    home = graph.artifacts['home-summary.json']
    _require(view['status'] == 'unsupported_view' and view['view_class'] == PANEL_CLASS
             and tuple(_identity(home[name]) for name in (*SCENE, 'panel')) == program.scene[:5],
             'footer_panel_changed')
    named_value = u64(io.read(*program.focus_key))
    named = graph.instance(named_value, program.focus_key[0], wanted_class=BACK_BUTTON_CLASS)
    io.pending_late_texts, io.pending_text_validators = [], []
    back = read_horizontal_back(graph, program.chain, named)
    _require(_identity(back['card_menu']) == program.scene[5], 'footer_cards_changed')
    (candidate_graph, label_field, target, field), = io.pending_late_texts
    _require(candidate_graph is graph and target is back and field == 'label', 'footer_label_source_unverified')
    structural_keys = tuple(io.saved)
    io.phase = 'end_recheck'
    io._recheck_group('read', structural_keys[text_start:], io.read)
    guard()
    observation, = read_late_text_batch(((graph, label_field),), io=io)
    _require(observation['dependency_rechecks_complete'] is True
             and observation['native_packet_id'] == io.session.packet_id, 'footer_text_unverified')
    label = _text(observation['text'], 'hmenu_footer_label_unverified')
    text_keys = tuple(io.saved)[len(structural_keys):]
    _recheck_structure(io, program, structural_keys, root_readers_changed=root_readers_changed)
    io.phase = 'hmenu_late_text'
    io._recheck_group('read', text_keys[::-1], io.read)
    io.phase = 'hmenu_final_selection'
    cards = graph.instances[number(back['card_menu']['as3'])]
    button = graph.instances[named_value]
    _require(not graph.value(cards, '_isFocused', 'boolean')
             and not graph.value(cards, '_isChildFocused', 'boolean')
             and graph.value(button, '_isFocused', 'boolean')
             and u64(io.read(*program.focus_key)) == named_value, 'footer_focus_changed')
    guard()
    return _prepare(program, context, graph, named, back, label)
