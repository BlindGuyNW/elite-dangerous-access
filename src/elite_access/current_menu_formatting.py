"""Pure speech formatting, Unicode chunking and stage-timing helpers for current menus.

Only verified fields from a prepared current-menu observation are formatted.
No availability, global modal state or whole-list count is inferred here.
"""
from __future__ import annotations

import unicodedata


_STAGE_TIME_KEYS = ('cold_native_end_return_ns', 'cold_compile_return_ns',
                    'prepare_return_ns', 'verify_entry_ns')
_STAGE_SEQUENCE_KEYS = ('capture_sequence', 'fence_sequence', 'observation_seq')
_STAGE_KEYS = frozenset((*_STAGE_TIME_KEYS, *_STAGE_SEQUENCE_KEYS, 'clock', 'reader_artifact_id',
                         'readback_completed_ns'))
_FRONTIER_CONNECTION_STATUS = "Can't connect to Frontier servers"


def _xml_text_supported(text):
    # Mirror the NVDA SSML transport's XML character boundary exactly.
    return all(c in '\t\n\r' or '\x20' <= c <= '\ud7ff' or
               '\ue000' <= c <= '\ufffd' or '\U00010000' <= c <= '\U0010ffff' for c in text)


def _publication_stage_timing(reader, cert):
    """Accept only the worker's bounded diagnostic record for this readback."""
    try:
        stages = getattr(reader, 'last_verify_stage_timing', None)
        if type(stages) is not dict:
            return None
        stages = stages.copy()
        if 'verification_route' in stages:
            if (stages['verification_route'] not in ('home_cold_final_recheck', 'menu_cold_final_recheck')
                    or stages['verify_entry_ns'] != cert.started_ns):
                return None
            expected_keys = _STAGE_KEYS | {'verification_route'}
        else:
            expected_keys = _STAGE_KEYS
        if any(type(key) is not str for key in stages) or stages.keys() != expected_keys:
            return None
        clock, artifact_id = stages['clock'], stages['reader_artifact_id']
        if (type(clock) is not str or clock != 'worker_monotonic_ns'
                or type(artifact_id) is not str or len(artifact_id) != 32
                or any(c not in '0123456789abcdef' for c in artifact_id)):
            return None
        if any(type(stages[key]) is not int or not 0 < stages[key] < 1 << 63
               for key in _STAGE_SEQUENCE_KEYS):
            return None
        for key in _STAGE_TIME_KEYS:
            value = stages[key]
            if value is not None and (type(value) is not int or not 0 <= value < 1 << 63):
                return None
        completed = stages['readback_completed_ns']
        if (stages['observation_seq'] != cert.observation_seq
                or type(completed) is not int or not 0 <= completed < 1 << 63
                or completed != cert.completed_ns):
            return None
        return stages
    except Exception:
        return None


def _focus_text_parts(prepared):
    """Only verified fields. No inferred enabled, selected or whole-list count."""
    content = prepared.content
    if content.focused is not True or not content.label:
        raise ValueError('current_focused_label_required')
    parts = [content.label]
    if content.value is not None:
        value = content.value
        parts.append(format(value, '.6g') if type(value) is float else str(value))
    if prepared.displayed_value is not None and prepared.displayed_value != content.value:
        parts.append(str(prepared.displayed_value))
    if prepared.expanded is not None:
        parts.append('펼쳐짐' if prepared.expanded else '접힘')
    if content.enabled is False:
        parts.append('사용할 수 없음')
    if content.position is not None and content.count is not None:
        # The reader's vector is a visible window, not the total logical list.
        parts.append(f'현재 표시 {content.count}개 중 {content.position}')
    help_description = None
    if prepared.scope in ('supported_help', 'supported_options'):
        if len(prepared.context_texts) != 1 or prepared.context_texts[0][0] != 'description':
            raise ValueError('current_card_description_required')
        description = prepared.context_texts[0][1]
        if prepared.scope == 'supported_help' and _xml_text_supported(description):
            normalized = description.replace('\r\n', '\n').replace('\r', '\n')
            body, separator, status = normalized.rpartition('\n\n')
            if separator and body.strip() and status == _FRONTIER_CONNECTION_STATUS:
                # This is verified display text. A separate input/activation
                # proof would be required to announce an enabled state.
                parts.insert(1, status)
                description = body
        if description.strip():
            description = (('설명: ' + description) if _xml_text_supported(description) else
                           '설명: 전달할 수 없는 제어 문자가 포함되어 있습니다')
            if prepared.scope == 'supported_help':
                help_description = description
            else:
                parts.append(description)
    if prepared.scope == 'local_settings_dialog':
        if tuple(name for name, _ in prepared.context_texts) != ('title', 'body'):
            raise ValueError('current_dialog_context_required')
        for name, text in prepared.context_texts:
            if text.strip():
                prefix = '제목: ' if name == 'title' else '내용: '
                parts.append(prefix + (text if _xml_text_supported(text) else
                    '전달할 수 없는 제어 문자가 포함되어 있습니다'))
    if prepared.scope == 'supported_session_list':
        if (len(prepared.context_texts) != 1 or prepared.context_texts[0][0] != 'preview_title'
                or not prepared.context_texts[0][1].strip()):
            raise ValueError('current_session_preview_title_required')
        parts.append('설명 제목: ' + prepared.context_texts[0][1])
    # CR is retained in the evidence; the speech transport accepts LF only.
    utterances = (', '.join(parts),)
    if help_description is not None:
        utterances += (help_description,)
    return tuple(text.replace('\r\n', '\n').replace('\r', '\n') for text in utterances)


def focus_text(prepared):
    return ', '.join(_focus_text_parts(prepared))


def _speech_chunks(text, limit=160):
    """Split normalized text without dropping any code point."""
    if type(text) is not str or type(limit) is not int or not 2 <= limit <= 4096:
        raise ValueError('current_menu_chunk_arguments_invalid')

    def safe_cut(value, end):
        while end > 0 and end < len(value) and (unicodedata.combining(value[end]) or
                0xfe00 <= ord(value[end]) <= 0xfe0f or 0x1f3fb <= ord(value[end]) <= 0x1f3ff or
                value[end] == '\u200d' or value[end - 1] == '\u200d'):
            end -= 1
        if end < len(value) and 0x1f1e6 <= ord(value[end]) <= 0x1f1ff:
            run = end
            while run > 0 and 0x1f1e6 <= ord(value[run - 1]) <= 0x1f1ff:
                run -= 1
            if (end - run) % 2:
                end -= 1
        return end

    chunks = []
    while text:
        end = len(text) if len(text) <= limit else safe_cut(text, limit)
        if not end:
            # A single extended cluster can exceed the ordinary target.
            # Keep it intact up to the unchanged transport limit.
            end = limit + 1
            while end < len(text) and end <= 4096 and safe_cut(text, end) != end:
                end += 1
            if end > 4096:
                raise ValueError('current_menu_unicode_cluster_too_long')
        if end < len(text):
            # Prefer the last safe word or sentence boundary at or before
            # the ordinary target; keep the delimiter as original text.
            boundary = next((index for index in range(end, 0, -1)
                if text[index - 1].isspace()
                and safe_cut(text, index) == index and text[:index].strip()), None)
            if boundary is None:
                boundary = next((index for index in range(end, 0, -1)
                    if text[index - 1] in '.!?。！？'
                    and safe_cut(text, index) == index and text[:index].strip()), None)
            if boundary is not None:
                end = boundary
        if end < len(text) and not text[end:].strip():
            # Preserve a complete trailing cluster and whitespace together
            # when they fit into the existing transport limit.
            if len(text) <= 4096:
                end = len(text)
            else:
                while end > 0 and not text[end:].strip():
                    end -= 1
                end = safe_cut(text, end)
                if not end:
                    raise ValueError('current_menu_whitespace_chunk_unrepresentable')
        if not text[:end].strip():
            # A whitespace run can exceed the ordinary target. Keep it intact
            # with its next nonspace, without crossing the transport limit.
            nonspace = next((i for i, char in enumerate(text) if not char.isspace()), None)
            if nonspace is None or nonspace >= 4096:
                raise ValueError('current_menu_whitespace_chunk_unrepresentable')
            end = nonspace + 1
            while end < len(text) and safe_cut(text, end) != end:
                end += 1
            if end > 4096:
                raise ValueError('current_menu_unicode_cluster_too_long')
        part, text = text[:end], text[end:]
        chunks.append(part)
    return tuple(chunks)


def _focus_batch_parts(prepared):
    if prepared.scope not in ('supported_help', 'supported_options', 'local_settings_dialog'):
        return None
    parts = _focus_text_parts(prepared)
    if len(parts) == 1 and len(parts[0]) <= 160:
        return None
    return parts


def _batch_chunks(parts):
    return tuple(chunk for part in parts for chunk in _speech_chunks(part))
