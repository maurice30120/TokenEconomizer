"""Read Vibe's unified-session checkpoint without requiring Vibe to be installed."""
import json
import glob
import hashlib
import os
import re


def _json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _projection_chunks(path, chunks):
    entries = []
    for chunk in chunks:
        if not isinstance(chunk, str) or not re.fullmatch(r'[a-zA-Z0-9]+', chunk):
            raise ValueError('invalid projection chunk')
        name = os.path.join(path, 'chunks', chunk + '.json')
        with open(name, 'rb') as f:
            raw = f.read().removesuffix(b'\n')
        if re.fullmatch(r'[0-9a-f]{64}', chunk) and hashlib.sha256(raw).hexdigest() != chunk:
            raise ValueError('projection checksum mismatch')
        data = json.loads(raw)
        if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
            raise ValueError('invalid projection history')
        entries.extend(data)
    return entries


def _projection_entries(path, manifest):
    """The session's public projection entries, oldest first: the projection chunks the
    manifest names, with the recovery journal replayed on top. Raises on anything the
    session recorded unreadably."""
    chunks = (manifest.get('projection_state') or {}).get('chunks')
    if not isinstance(chunks, list):
        raise ValueError('missing projection history')
    entries = _projection_chunks(path, chunks)
    segment = manifest.get('recovery_journal_segment') or {}
    journal = segment.get('path')
    first = segment.get('first_sequence')
    if not isinstance(journal, str) or not re.fullmatch(r'journal/[0-9]{16}\.jsonl', journal) or type(first) is not int:
        raise ValueError('invalid recovery journal')
    previous, sequence = None, first
    journal_path = os.path.join(path, journal)
    with open(journal_path, 'rb') as f:
        before = os.fstat(f.fileno())
        for line in f:
            if not line.endswith(b'\n'):
                raise ValueError('incomplete recovery journal')
            raw = line[:-1]
            marker = b',"record_sha256":"'
            start = raw.rfind(marker)
            if start < 0:
                raise ValueError('missing journal digest')
            digest_start = start + len(marker)
            digest_end = digest_start + 64
            digest = raw[digest_start:digest_end].decode('ascii')
            if raw[digest_end:digest_end + 1] != b'"' or hashlib.sha256(raw[:start] + raw[digest_end + 1:]).hexdigest() != digest:
                raise ValueError('journal digest mismatch')
            row = json.loads(raw)
            if row.get('sequence') != sequence or row.get('previous_record_sha256') != previous:
                raise ValueError('journal sequence mismatch')
            sequence, previous = sequence + 1, digest
            if row.get('type') != 'projection_delta':
                continue
            for op in row['payload']['delta']:
                kind = op.get('op')
                if kind == 'set_envelope':
                    continue
                if kind == 'set_history_entries':
                    entries = op['entries']
                elif kind == 'append_entry':
                    entries.append(op['entry'])
                elif kind == 'remove_entry':
                    remaining = [entry for entry in entries if entry.get('id') != op['id']]
                    if len(remaining) == len(entries):
                        raise ValueError('unknown removed projection entry')
                    entries = remaining
                elif kind == 'replace_entry':
                    index = next((i for i, entry in enumerate(entries) if entry.get('id') == op['id']), None)
                    if index is None:
                        raise ValueError('unknown replaced projection entry')
                    entries[index] = op['entry']
                else:
                    raise ValueError('unknown projection operation')
    after = os.stat(journal_path)
    if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError('journal changed while reading')
    return entries


def _projection(path, current, manifest):
    entries = _projection_entries(path, manifest)
    if _json(os.path.join(path, 'CURRENT')) != current:
        raise ValueError('checkpoint changed while reading')
    messages = []
    for entry in entries:
        kind = entry.get('type')
        if kind == 'message' and entry.get('role') in ('user', 'assistant'):
            if entry.get('generationStatus') != 'completed' or (entry.get('outcome') or {}).get('type') == 'discarded':
                continue
            content = entry.get('content') or []
            if not isinstance(content, list):
                raise ValueError('invalid projected message')
            messages.append({'message': {'role': entry['role'], 'content': content}})
        elif kind == 'effect' and (entry.get('detail') or {}).get('kind') == 'tool':
            detail, state = entry['detail'], entry.get('state') or {}
            call_id, name = entry.get('toolCallId'), detail.get('toolName')
            if not call_id or not name:
                raise ValueError('tool effect without identity')
            if state.get('status') not in ('completed', 'failed'):
                continue
            args = detail.get('input') or {}
            if not isinstance(args, dict):
                raise ValueError('invalid projected tool input')
            output = state.get('output') or {}
            if not isinstance(output, dict):
                raise ValueError('invalid projected tool output')
            parts = output.get('content') or []
            text = '\n'.join(part.get('text', '') for part in parts if isinstance(part, dict) and part.get('type') == 'text')
            if not text and output.get('structured_content') is not None:
                text = json.dumps(output['structured_content'], ensure_ascii=False)
            if not text:
                text = state.get('outputText') or ''
            messages.append({'message': {'role': 'assistant', 'content': [{'type': 'tool_call', 'id': call_id, 'name': name, 'arguments': {'value': args}}]}})
            messages.append({'message': {'role': 'tool', 'content': [{'type': 'text', 'text': text}], 'tool_call_id': call_id, 'outcome': 'success' if state.get('status') == 'completed' and output.get('type') != 'failure' else 'error'}})
    return messages


def _recorded(path):
    """Whether `path` is itself a session directory: it holds what these readers open."""
    return (os.path.isfile(os.path.join(path, 'CURRENT'))
            or os.path.isfile(os.path.join(path, 'messages.jsonl')))


def _session_dir(path):
    """The one session recorded at `path`: the directory itself, or the store holding it.

    A caller that knows the session's id hands these readers the session directory. One that
    cannot -- a task container mints the id and writes it only at the end, so the attempt
    attests the STORE the CLI writes into -- hands the store. Both are answered here, in the
    reader every caller shares, rather than by each caller resolving the store itself: a store
    holding zero or two sessions is refused instead of guessed, because "this recording" would
    otherwise be a guess (see `experiments/te_bench/code_memory_stage.py::_native_session_dir`).
    """
    if not os.path.isdir(path) or _recorded(path):
        return path
    try:
        found = [entry.path for entry in os.scandir(path)
                 if entry.is_dir() and _recorded(entry.path)]
    except OSError:
        return path
    if len(found) != 1:
        raise ValueError(f'{len(found)} sessions recorded under {path}')
    return found[0]


def messages(path):
    path = _session_dir(path)
    legacy = os.path.join(path, 'messages.jsonl')
    if os.path.isfile(legacy):
        entries = []
        with open(legacy, encoding='utf-8') as f:
            for line in f:
                m = json.loads(line)
                if not isinstance(m, dict):
                    raise ValueError('invalid native message')
                content = m.get('content') or ''
                content = ([{'type': 'text', 'text': content}] if content else []) if isinstance(content, str) else content
                if not isinstance(content, list):
                    raise ValueError('invalid native content')
                if m.get('role') == 'assistant':
                    for call in m.get('tool_calls') or []:
                        func = call.get('function') or {}
                        try:
                            args = json.loads(func.get('arguments') or '{}')
                        except (TypeError, ValueError):
                            args = {}
                        content.append({'type': 'tool_call', 'id': call.get('id'), 'name': func.get('name'), 'arguments': {'value': args if isinstance(args, dict) else {}}})
                if m.get('injected'):
                    continue
                entries.append({'message': {'role': m.get('role'), 'content': content,
                                            'tool_call_id': m.get('tool_call_id'),
                                            'outcome': 'success'}})
        return entries
    current = _json(os.path.join(path, 'CURRENT'))
    generation = current['generation']
    if not isinstance(generation, str) or not re.fullmatch(r'[0-9]+', generation):
        raise ValueError('invalid generation')
    manifest_path = os.path.join(path, 'generations', generation, 'manifest.json')
    if current.get('manifest_sha256'):
        with open(manifest_path, 'rb') as f:
            if hashlib.sha256(f.read().removesuffix(b'\n')).hexdigest() != current['manifest_sha256']:
                raise ValueError('manifest checksum mismatch')
    manifest = _json(manifest_path)
    checkpoint_path = os.path.join(path, 'generations', generation, 'checkpoint.json')
    if os.path.exists(checkpoint_path):
        with open(checkpoint_path, 'rb') as f:
            checkpoint_raw = f.read().removesuffix(b'\n')
        digest = (manifest.get('checkpoint') or {}).get('sha256')
        if digest and hashlib.sha256(checkpoint_raw).hexdigest() != digest:
            raise ValueError('checkpoint checksum mismatch')
        if json.loads(checkpoint_raw).get('compaction_count', 0):
            return _projection(path, current, manifest)
    chunks = manifest['checkpoint']['chunks']
    if not isinstance(chunks, list):
        raise ValueError('invalid chunks')
    out = []
    for chunk in chunks:
        if not isinstance(chunk, str) or not re.fullmatch(r'[a-zA-Z0-9]+', chunk):
            raise ValueError('invalid chunk')
        chunk_path = os.path.join(path, 'chunks', chunk + '.json')
        if re.fullmatch(r'[0-9a-f]{64}', chunk):
            with open(chunk_path, 'rb') as f:
                if hashlib.sha256(f.read().removesuffix(b'\n')).hexdigest() != chunk:
                    raise ValueError('chunk checksum mismatch')
        data = _json(chunk_path)
        if not isinstance(data, list):
            raise ValueError('invalid messages')
        out.extend(data)
    if _json(os.path.join(path, 'CURRENT')) != current:
        raise ValueError('checkpoint changed while reading')
    return out


def tool_effects(path, *, strict=False):
    """The tool calls the session's own projection records, oldest first, as
    `{tool_call_id, name, input, status, structured}`: the record the session itself kept of
    what each tool returned -- the tool's own structured result, never the text a hook may
    have appended to a result's rendering. A legacy `messages.jsonl` session records no tool
    effects. Anything unreadable yields none by default, while a strict caller is given the
    underlying error instead, so a corrupt projection is not read as an empty one."""
    try:
        path = _session_dir(path)
    except (OSError, ValueError):
        if strict:
            raise
        return []
    if os.path.isfile(os.path.join(path, 'messages.jsonl')):
        if strict:
            raise ValueError("no native tool projection")
        return []
    try:
        current = _json(os.path.join(path, 'CURRENT'))
        generation = current['generation']
        if not isinstance(generation, str) or not re.fullmatch(r'[0-9]+', generation):
            raise ValueError('invalid generation')
        manifest_path = os.path.join(path, 'generations', generation, 'manifest.json')
        if current.get('manifest_sha256'):
            with open(manifest_path, 'rb') as f:
                if hashlib.sha256(f.read().removesuffix(b'\n')).hexdigest() != current['manifest_sha256']:
                    raise ValueError('manifest checksum mismatch')
        manifest = _json(manifest_path)
        entries = _projection_entries(path, manifest)
        if _json(os.path.join(path, 'CURRENT')) != current:
            raise ValueError('checkpoint changed while reading')
    except (OSError, ValueError, KeyError, TypeError):
        if strict:
            raise
        return []
    effects, order = {}, []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get('type') != 'effect':
            continue
        detail = entry.get('detail') or {}
        call_id = entry.get('toolCallId')
        if detail.get('kind') != 'tool' or not call_id:
            continue
        if call_id not in effects:
            order.append(call_id)
        state = entry.get('state') or {}
        output = state.get('output') or {}
        effects[call_id] = {'tool_call_id': call_id, 'name': detail.get('toolName'),
                            'input': detail.get('input') or {}, 'status': state.get('status'),
                            'structured': output.get('structured_content')
                                          if isinstance(output, dict) else None}
    return [effects[call_id] for call_id in order]


def _tool_names(path):
    names = {}
    if os.path.exists(os.path.join(path, 'CURRENT')):
        current = _json(os.path.join(path, 'CURRENT'))
        generation = current.get('generation', '')
        if not re.fullmatch(r'[0-9]+', generation):
            raise ValueError('invalid generation')
        manifest = _json(os.path.join(path, 'generations', generation, 'manifest.json'))
        chunks = (manifest.get('projection_state') or {}).get('chunks', [])
        if not isinstance(chunks, list):
            raise ValueError('invalid projection history')
        for entry in _projection_chunks(path, chunks):
            detail = entry.get('detail') or {}
            if entry.get('type') == 'effect' and entry.get('toolCallId') and detail.get('toolName'):
                names[entry['toolCallId']] = detail['toolName']
    for journal in sorted(glob.glob(os.path.join(path, 'journal', '*.jsonl'))):
        with open(journal, encoding='utf-8') as f:
            for line in f:
                row = json.loads(line)
                if row.get('type') != 'projection_delta':
                    continue
                for op in (row.get('payload') or {}).get('delta', []):
                    entry = op.get('entry') or {}
                    detail = entry.get('detail') or {}
                    if entry.get('type') == 'effect' and entry.get('toolCallId') and detail.get('toolName'):
                        names[entry['toolCallId']] = detail['toolName']
    return names


def vibe_prompts(events):
    """Every prompt the person gave, in file order, as `(position, emitted_at, text)`: a user
    message's own text blocks, less the text a hook added (marked `vibe.hookContext`), so
    hook-added text starts no work sequence of its own. Vibe records no message time in these
    entries; the emitted time is None and the order stays the file's."""
    out = []
    for position, event in enumerate(events):
        m = event.get("message") if isinstance(event, dict) else None
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        blocks = m.get("content")
        if not isinstance(blocks, list):
            continue
        text = "\n".join(block.get("text", "") for block in blocks if isinstance(block, dict)
                         and block.get("type") == "text"
                         and not ((block.get("_meta") or {}).get("vibe.hookContext")))
        if text.strip():
            out.append((position, None, text))
    return out


def vibe_replies(events):
    """Every message the agent itself wrote, in file order, as `(position, calls, text)`: its
    `text` blocks joined and how many `tool_call` blocks it carried."""
    out = []
    for position, event in enumerate(events):
        m = event.get("message") if isinstance(event, dict) else None
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        blocks = m.get("content")
        if not isinstance(blocks, list):
            continue
        calls = sum(1 for block in blocks
                    if isinstance(block, dict) and block.get("type") == "tool_call")
        text = "\n".join(block.get("text", "") for block in blocks
                         if isinstance(block, dict) and block.get("type") == "text")
        out.append((position, calls, text))
    return out


def to_claude(path, out):
    try:
        entries = messages(path)
        current_path = os.path.join(path, 'CURRENT')
        compacted = False
        if os.path.exists(current_path):
            current = _json(current_path)
            checkpoint = os.path.join(path, 'generations', current['generation'], 'checkpoint.json')
            compacted = os.path.exists(checkpoint) and bool(_json(checkpoint).get('compaction_count', 0))
        names = {} if compacted else _tool_names(path)
        converted = []
        for entry in entries:
            m = entry['message']
            role = m['role']
            content = m.get('content') or []
            if not isinstance(content, list):
                raise ValueError('invalid content')
            if role == 'user':
                text = '\n'.join(b.get('text', '') for b in content if b.get('type') == 'text' and not (b.get('_meta') or {}).get('vibe.hookContext'))
                converted.append({'type': 'user', 'message': {'role': 'user', 'content': text}})
            elif role == 'assistant':
                blocks = []
                for b in content:
                    if b.get('type') == 'tool_call':
                        args = b.get('arguments') or {}
                        blocks.append({'type': 'tool_use', 'id': b.get('id'), 'name': names.get(b.get('id'), b.get('name')), 'input': args.get('value') or {}})
                    elif b.get('type') == 'text':
                        blocks.append({'type': 'text', 'text': b.get('text', '')})
                converted.append({'type': 'assistant', 'message': {'role': 'assistant', 'content': blocks}})
            elif role == 'tool':
                text = '\n'.join(b.get('text', '') for b in content if b.get('type') == 'text')
                converted.append({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': m.get('tool_call_id'), 'content': text, 'is_error': m.get('outcome') != 'success'}]}})
        with open(out, 'w', encoding='utf-8') as f:
            for row in converted:
                f.write(json.dumps(row) + '\n')
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def usage(path):
    result = {'input_tokens': None, 'output_tokens': None, 'cache_read_input_tokens': None,
              'cache_creation_input_tokens': None, 'requests': None, 'model': None,
              'cost_usd_vendor': None, 'api_cost_estimate': None, 'usage_status': 'absent'}
    models = set()
    try:
        config = _json(os.path.join(path, 'meta.json')).get('config') or {}
        model = config.get('model_name')
        if isinstance(model, str) and model:
            models.add(model)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    try:
        data = _json(os.path.join(path, 'listing-summary.json'))['entry']['session']['tokenUsage']
        if isinstance(data, dict):
            for field, key in [('input_tokens', 'inputTokens'), ('output_tokens', 'outputTokens'),
                               ('cache_read_input_tokens', 'cachedInputTokens')]:
                value = data.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    result[field] = value
            if result['input_tokens'] is not None and result['cache_read_input_tokens'] is not None:
                # Vibe includes cached prompt tokens in input. Even inconsistent counters
                # must not leave them charged again as fresh input; usage stays partial.
                result['input_tokens'] = max(0, result['input_tokens'] - result['cache_read_input_tokens'])
            result['usage_status'] = 'partial'
    except (OSError, ValueError, TypeError, KeyError):
        pass
    try:
        intents, completions = set(), {}
        paths = sorted(glob.glob(os.path.join(path, 'journal', '*.jsonl')))
        for journal in paths:
            with open(journal, encoding='utf-8') as f:
                for line in f:
                    row = json.loads(line)
                    payload = row.get('payload') or {}
                    # A saved session may have switched models. Never apply the final
                    # metadata's model to counters that include a different recorded one.
                    model = (((payload.get('session_api') or {}).get('agent_config') or {}).get(
                        'completion') or {}).get('model')
                    if isinstance(model, str) and model:
                        models.add(model)
                    if row.get('type') == 'action_intent' and payload.get('kind') == 'completion':
                        intents.add(payload.get('action_id'))
                    elif row.get('type') == 'action_result':
                        event = payload.get('result') or {}
                        if event.get('type') == 'completion_succeeded':
                            completions[payload.get('action_id')] = event.get('result', {}).get('usage')
        keys = ('input_tokens', 'output_tokens', 'cached_input_tokens', 'cache_write_tokens')
        if intents and intents == completions.keys() and None not in intents and all(
                isinstance(u, dict) and all(isinstance(u.get(k), int) and not isinstance(u[k], bool)
                                            and u[k] >= 0 for k in keys)
                for u in completions.values()):
            totals = {k: sum(u[k] for u in completions.values()) for k in keys}
            if (totals['input_tokens'] - totals['cached_input_tokens'] == result['input_tokens'] and
                    totals['output_tokens'] == result['output_tokens'] and
                    totals['cached_input_tokens'] == result['cache_read_input_tokens'] and
                    totals['input_tokens'] >= totals['cached_input_tokens']):
                result.update(input_tokens=totals['input_tokens'] - totals['cached_input_tokens'],
                              cache_creation_input_tokens=totals['cache_write_tokens'],
                              requests=len(intents), usage_status='complete')
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if len(models) == 1:
        from .. import api_pricing
        result['model'] = next(iter(models))
        result['api_cost_estimate'] = api_pricing.estimate(result, result['model'])
    return result
