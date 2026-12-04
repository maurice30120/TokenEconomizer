"""Read Vibe's unified-session checkpoint without requiring Vibe to be installed."""
import json
import os
import re


def _json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def messages(path):
    current = _json(os.path.join(path, 'CURRENT'))
    generation = current['generation']
    if not isinstance(generation, str) or not re.fullmatch(r'[0-9]+', generation):
        raise ValueError('invalid generation')
    manifest = _json(os.path.join(path, 'generations', generation, 'manifest.json'))
    chunks = manifest['checkpoint']['chunks']
    if not isinstance(chunks, list):
        raise ValueError('invalid chunks')
    out = []
    for chunk in chunks:
        if not isinstance(chunk, str) or not re.fullmatch(r'[a-zA-Z0-9]+', chunk):
            raise ValueError('invalid chunk')
        data = _json(os.path.join(path, 'chunks', chunk + '.json'))
        if not isinstance(data, list):
            raise ValueError('invalid messages')
        out.extend(data)
    return out


def to_claude(path, out):
    try:
        entries = messages(path)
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
                        blocks.append({'type': 'tool_use', 'id': b.get('id'), 'name': b.get('name'), 'input': args.get('value') or {}})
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
            result['usage_status'] = 'partial'
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return result
