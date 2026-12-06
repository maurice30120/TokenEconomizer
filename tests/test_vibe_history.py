"""Contracts against a Vibe 3.2.0 local-provider checkpoint capture."""
import json
from pathlib import Path

from fixtures import unified_session
from tokeneconomizer.plugin.hosts import Vibe

FIXTURE = Path(__file__).parent / 'fixtures' / 'vibe-unified'


def test_native_checkpoint_folds_the_prompt_and_tool_result(tmp_path):
    session = unified_session(tmp_path / 'session', (FIXTURE / 'messages.json').read_text())
    out = Vibe().mechanism_trace(str(session), str(tmp_path))
    lines = [json.loads(line) for line in Path(out).read_text().splitlines()]
    assert lines[0]['message']['content'] == 'Inspect uniquely_named_function'
    call = lines[1]['message']['content'][0]
    result = lines[2]['message']['content'][0]
    assert (call['id'], call['name'], call['input']['command']) == ('call_1', 'bash', 'printf vibe-ok')
    assert result['tool_use_id'] == 'call_1' and 'vibe-ok' in result['content']


def test_discover_native_session_once_and_report_unknown_usage(tmp_path):
    home = tmp_path / 'home'
    session = home / 'logs/session/unified/id-1'
    session.mkdir(parents=True)
    (session / 'meta.json').write_text(json.dumps({'session_id': 'id-1', 'origin_directory': str(tmp_path)}))
    (session / 'CURRENT').write_text('{}')
    host = Vibe()
    found = host.history({'VIBE_HOME': str(home)}, [str(home / 'logs/session')])
    assert len(found) == 1 and found[0]['session_id'] == 'id-1'
    assert host.session_usage(str(session))['input_tokens'] is None
    assert host.session_usage(str(session))['cost_usd_vendor'] is None


def test_corrupt_checkpoint_is_reported_as_unreadable(tmp_path):
    session = tmp_path / 'session'
    session.mkdir()
    (session / 'CURRENT').write_text('{')
    assert Vibe().mechanism_trace(str(session), str(tmp_path)) is None
    assert Vibe().prompt_count(str(session)) is None


def test_history_import_folds_captured_session_once(tmp_path):
    import os
    import time
    from tokeneconomizer.plugin import history
    from tokeneconomizer.plugin.context import LiveContext

    repo = tmp_path / 'repo'
    repo.mkdir()
    session = unified_session(tmp_path / 'vibe/logs/session/unified/id-1',
                              (FIXTURE / 'messages.json').read_text(),
                              sid='id-1', cwd=str(repo))
    old = time.time() - 3600
    for path in session.rglob('*'):
        os.utime(path, (old, old))
    env = {'VIBE_HOME': str(tmp_path / 'vibe'), 'TOKENECONOMIZER_HOME': str(tmp_path / 'state'),
           'TE_MICROSKILLS': 'envfacts', 'TE_LOOPGUARD': 'off', 'TE_TOOLPRUNE': 'off'}
    ctx = LiveContext.build(Vibe(), str(repo), env)
    result = history.run(ctx)
    assert result['imported'] == 1, result
    assert len(ctx.store.read_lines('ledger.jsonl')) == 1
    assert history.plan(ctx)['skipped']['already_folded'] == 1


def test_history_import_leaves_a_side_call_session_out(tmp_path):
    """A side call (`vibe -p` in a throwaway directory) writes a unified session under the
    same VIBE_HOME, and the directory is gone by the time an import runs. Discovery still
    finds it; the import folds only this repository's session and counts none of its usage."""
    import os
    import time
    from tokeneconomizer.plugin import history
    from tokeneconomizer.plugin.context import LiveContext

    repo = tmp_path / 'repo'
    repo.mkdir()
    messages = (FIXTURE / 'messages.json').read_text()
    ours = unified_session(tmp_path / 'vibe/logs/session/unified/id-1', messages,
                           sid='id-1', cwd=str(repo))
    side = unified_session(tmp_path / 'vibe/logs/session/unified/te-side', messages,
                           sid='te-side', cwd=str(tmp_path / 'te-side-throwaway'))
    (side / 'listing-summary.json').write_text(json.dumps(
        {'entry': {'session': {'tokenUsage': {'inputTokens': 900000, 'outputTokens': 900,
                                              'cachedInputTokens': 0}}}}))
    (ours / 'listing-summary.json').write_text(json.dumps(
        {'entry': {'session': {'tokenUsage':
                               json.loads((FIXTURE / 'usage.json').read_text())}}}))
    (ours / 'journal/0001.jsonl').write_text((FIXTURE / 'usage-journal.json').read_text())
    old = time.time() - 3600
    for session in (ours, side):
        for path in session.rglob('*'):
            os.utime(path, (old, old))
    env = {'VIBE_HOME': str(tmp_path / 'vibe'), 'TOKENECONOMIZER_HOME': str(tmp_path / 'state'),
           'TE_MICROSKILLS': 'envfacts', 'TE_LOOPGUARD': 'off', 'TE_TOOLPRUNE': 'off'}
    ctx = LiveContext.build(Vibe(), str(repo), env)
    found = {log['session_id'] for log in Vibe().history(env)}
    assert found == {'id-1', 'te-side'}
    assert [s['id'] for s in history.plan(ctx)['sessions']] == ['id-1']
    result = history.run(ctx)
    assert result['imported'] == 1, result
    rows = [r for r in ctx.store.read_lines('ledger.jsonl') if r.get('kind') == 'session']
    assert len(rows) == 1 and rows[0]['session_id'] == 'id-1', rows
    assert rows[0]['input_tokens'] == 20 and rows[0]['output_tokens'] == 4, rows[0]
    assert 'te-side' not in (ctx.store.read('folded.json') or {})


def test_native_usage_counts_each_completion_once_and_preserves_unknown_cost(tmp_path):
    session = tmp_path / 'session'
    (session / 'journal').mkdir(parents=True)
    usage = json.loads((FIXTURE / 'usage.json').read_text())
    (session / 'listing-summary.json').write_text(json.dumps({'entry': {'session': {'tokenUsage': usage}}}))
    capture = (FIXTURE / 'usage-journal.json').read_text()
    (session / 'journal/0001.jsonl').write_text(capture + capture)
    result = Vibe().session_usage(str(session))
    assert result['usage_status'] == 'complete'
    assert (result['input_tokens'], result['output_tokens'], result['requests']) == (20, 4, 2)
    assert result['cost_usd_vendor'] is None
    (session / 'journal/0001.jsonl').write_text(capture.splitlines()[0] + '\n')
    assert Vibe().session_usage(str(session))['usage_status'] == 'partial'


def test_qualified_tool_name_from_native_effect(tmp_path):
    session = unified_session(tmp_path / 'session', (FIXTURE / 'messages.json').read_text())
    (session / 'journal/0001.jsonl').write_text((FIXTURE / 'effect.json').read_text() + '\n')
    out = Vibe().mechanism_trace(str(session), str(tmp_path))
    lines = [json.loads(line) for line in Path(out).read_text().splitlines()]
    assert lines[1]['message']['content'][0]['name'] == 'file_system.bash'


def test_legacy_native_messages_are_discovered_and_folded(tmp_path):
    home = tmp_path / 'home'
    session = home / 'logs/session/session_short'
    session.mkdir(parents=True)
    (session / 'meta.json').write_text(json.dumps({'session_id': 'full-id', 'origin_directory': str(tmp_path)}))
    (session / 'messages.jsonl').write_text('\n'.join(json.dumps(x) for x in [
        {'role': 'user', 'content': 'Question'},
        {'role': 'assistant', 'tool_calls': [{'id': 'tool-1', 'function': {'name': 'file_system.read', 'arguments': '{"path":"a"}'}}]},
        {'role': 'tool', 'tool_call_id': 'tool-1', 'content': 'file content'},
    ]) + '\n')
    host = Vibe()
    found = host.history({'VIBE_HOME': str(home)})
    assert len(found) == 1 and found[0]['session_id'] == 'full-id'
    out = host.mechanism_trace(found[0]['path'], str(tmp_path))
    rows = [json.loads(line) for line in Path(out).read_text().splitlines()]
    assert rows[1]['message']['content'][0]['id'] == 'tool-1'
    assert rows[2]['message']['content'][0]['tool_use_id'] == 'tool-1'


def test_status_reports_usage_completeness_and_unknown_cost(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext
    ctx = LiveContext.build(Vibe(), str(tmp_path), {'TOKENECONOMIZER_HOME': str(tmp_path / 'state')})
    for status in ('complete', 'partial', 'absent'):
        ctx.store.append('ledger.jsonl', {'kind': 'session', 'host': 'vibe', 'usage_status': status,
                                         'effective_tokens': 818.8 if status == 'complete' else None})
    monkeypatch.setattr(cli, '_ctx', lambda args: ctx)
    cli.cmd_status(SimpleNamespace(json=False, explain=False))
    out = capsys.readouterr().out
    assert '1 complete' in out and '1 partial' in out and '1 absent' in out
    assert 'cost unknown' in out
    cli.cmd_status(SimpleNamespace(json=True, explain=False))
    status = json.loads(capsys.readouterr().out)
    assert status['vibe_usage']['cost_usd'] is None


def test_compacted_native_projection_retains_prompt_tool_and_reply(tmp_path):
    import gzip
    with gzip.open(FIXTURE / 'compacted-projection.json.gz', 'rt') as f:
        capture = f.read()
    session = unified_session(
        tmp_path / 'session', capture,
        manifest={'checkpoint': {'chunks': []}, 'projection_state': {'chunks': ['capture']},
                  'recovery_journal_segment': {'path': 'journal/0000000000000002.jsonl',
                                               'first_sequence': 2}},
        checkpoint={'compaction_count': 1})
    (session / 'journal/0000000000000002.jsonl').write_text('')
    out = Vibe().mechanism_trace(str(session), str(tmp_path))
    rows = [json.loads(line) for line in Path(out).read_text().splitlines()]
    assert rows[0]['message']['content'].startswith('Inspect uniquely_named_function')
    call = rows[1]['message']['content'][0]
    result = rows[2]['message']['content'][0]
    assert (call['id'], call['name']) == ('call_1', 'file_system.bash')
    assert result['tool_use_id'] == 'call_1' and 'vibe-ok' in result['content']
    assert rows[-1]['message']['content'][0]['text'] == 'Done.'



def test_qualified_name_survives_pruned_journal(tmp_path):
    event = json.loads((FIXTURE / 'effect.json').read_text())
    effect = next(op['entry'] for op in event['payload']['delta'] if op.get('entry', {}).get('type') == 'effect')
    session = unified_session(tmp_path / 'session', (FIXTURE / 'messages.json').read_text(),
                              effects=[effect])
    out = Vibe().mechanism_trace(str(session), str(tmp_path))
    lines = [json.loads(line) for line in Path(out).read_text().splitlines()]
    assert lines[1]['message']['content'][0]['name'] == 'file_system.bash'


def test_compacted_projection_replays_updates_and_rejects_corrupt_journal(tmp_path):
    import gzip
    import hashlib
    with gzip.open(FIXTURE / 'compacted-projection.json.gz', 'rt') as f:
        entries = json.load(f)
    session = unified_session(
        tmp_path / 'session', json.dumps(entries),
        manifest={'checkpoint': {'chunks': []}, 'projection_state': {'chunks': ['capture']},
                  'recovery_journal_segment': {'path': 'journal/0000000000000002.jsonl',
                                               'first_sequence': 2}},
        checkpoint={'compaction_count': 1})
    user = next(e for e in entries if e.get('role') == 'user')
    replacement = dict(user, content=[{'type': 'text', 'text': 'Updated request'}])
    ops = [{'op': 'replace_entry', 'id': user['id'], 'entry': replacement}]
    row = {'sequence': 2, 'previous_record_sha256': None, 'recovery_journal_record_version': 1,
           'type': 'projection_delta', 'payload': {'delta': ops}}
    def canonical(data):
        return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    row['record_sha256'] = hashlib.sha256(canonical(row)).hexdigest()
    journal = session / 'journal/0000000000000002.jsonl'
    journal.write_bytes(canonical(row) + b'\n')
    out = Vibe().mechanism_trace(str(session), str(tmp_path))
    assert json.loads(Path(out).read_text().splitlines()[0])['message']['content'] == 'Updated request'
    journal.write_bytes(canonical(row).replace(b'Updated request', b'Corrupt request') + b'\n')
    assert Vibe().mechanism_trace(str(session), str(tmp_path)) is None


def test_toolprune_cli_counts_qualified_calls_and_shows_recommendations(tmp_path, monkeypatch, capsys):
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext

    repo = tmp_path / 'repo'
    repo.mkdir()
    env = {'TOKENECONOMIZER_HOME': str(tmp_path / 'state'), 'TE_MICROSKILLS': 'envfacts',
           'TE_TOOLPRUNE_MIN_SESSIONS': '1', 'TE_TOOLPRUNE_EVIDENCE': '1',
           'TE_LOOPGUARD': 'off'}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    ctx = LiveContext.build(Vibe(), str(repo), dict(__import__('os').environ))
    assert cli.main(['--cwd', str(repo), '--host', 'vibe', 'toolprune', 'refresh-catalog']) == 1
    assert cli.main(['--cwd', str(repo), '--host', 'vibe', 'toolprune', 'refresh-catalog',
                     'file_system.read', 'mcp.server.unused']) == 0
    calls = [{'type': 'tool_call', 'id': str(i), 'name': name, 'arguments': {'value': {}}} for i, name in enumerate(['file_system.read', 'file_system.read', 'mcp.server.used'])]
    messages = [{'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'inspect'}]}}, {'message': {'role': 'assistant', 'content': calls}}]
    messages.extend({'message': {'role': 'tool', 'tool_call_id': str(i), 'outcome': 'success',
                                 'content': [{'type': 'text', 'text': 'ok'}]}} for i in range(3))
    session = unified_session(tmp_path / 'session', json.dumps(messages),
                              end='2025-01-01T00:00:00Z',
                              manifest={'created_at': '2025-01-01T00:00:01Z'})
    ctx.store.write('sessions/s1.json', {'transcript': str(session), 'cwd': str(repo)})
    assert cli.main(['--cwd', str(repo), '--host', 'vibe', 'fold', '--session', 's1']) == 0
    assert cli.main(['--cwd', str(repo), '--host', 'vibe', 'toolprune']) == 0
    out = capsys.readouterr().out
    assert 'file_system.read: 2' in out
    assert 'mcp.server.used: 1' in out
    assert 'proposed: mcp.server.unused' in out
    assert cli.main(['--cwd', str(repo), '--host', 'vibe', 'toolprune', 'apply']) == 1
    assert not (repo / '.claude').exists()
