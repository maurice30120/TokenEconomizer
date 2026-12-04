"""Read Vibe's unified-session checkpoint without requiring Vibe to be installed."""
import json
import glob
import hashlib
import os
import re


def _json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def messages(path):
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
    if os.path.exists(checkpoint_path) and _json(checkpoint_path).get('compaction_count', 0):
        raise ValueError('compacted Vibe context does not contain the full transcript')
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


def _tool_names(path):
    names = {}
    if os.path.exists(os.path.join(path, 'CURRENT')):
        current = _json(os.path.join(path, 'CURRENT'))
        generation = current.get('generation', '')
        if not re.fullmatch(r'[0-9]+', generation):
            raise ValueError('invalid generation')
        manifest = _json(os.path.join(path, 'generations', generation, 'manifest.json'))
        for chunk in (manifest.get('projection_state') or {}).get('chunks', []):
            if not isinstance(chunk, str) or not re.fullmatch(r'[a-zA-Z0-9]+', chunk):
                raise ValueError('invalid projection chunk')
            chunk_path = os.path.join(path, 'chunks', chunk + '.json')
            if re.fullmatch(r'[0-9a-f]{64}', chunk):
                with open(chunk_path, 'rb') as f:
                    if hashlib.sha256(f.read().removesuffix(b'\n')).hexdigest() != chunk:
                        raise ValueError('projection checksum mismatch')
            for entry in _json(chunk_path):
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


def to_claude(path, out):
    try:
        entries = messages(path)
        names = _tool_names(path)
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
              'cost_usd_vendor': None, 'usage_status': 'absent'}
    try:
        data = _json(os.path.join(path, 'listing-summary.json'))['entry']['session']['tokenUsage']
        if isinstance(data, dict):
            for field, key in [('input_tokens', 'inputTokens'), ('output_tokens', 'outputTokens'),
                               ('cache_read_input_tokens', 'cachedInputTokens')]:
                value = data.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    result[field] = value
            if (result['input_tokens'] is not None and result['cache_read_input_tokens'] is not None
                    and result['input_tokens'] >= result['cache_read_input_tokens']):
                result['input_tokens'] -= result['cache_read_input_tokens']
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
    return result
