"""Contracts against a Vibe 3.2.0 local-provider checkpoint capture."""
import json
from pathlib import Path

from tokeneconomizer.plugin.hosts import Vibe

FIXTURE = Path(__file__).parent / 'fixtures' / 'vibe-unified'


def test_native_checkpoint_folds_the_prompt_and_tool_result(tmp_path):
    session = tmp_path / 'session'
    (session / 'generations' / '0001').mkdir(parents=True)
    (session / 'chunks').mkdir()
    (session / 'CURRENT').write_text(json.dumps({'generation': '0001'}))
    (session / 'generations' / '0001' / 'manifest.json').write_text(json.dumps({'checkpoint': {'chunks': ['capture']}}))
    (session / 'chunks' / 'capture.json').write_text((FIXTURE / 'messages.json').read_text())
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
    session = tmp_path / 'vibe/logs/session/unified/id-1'
    (session / 'generations/0001').mkdir(parents=True)
    (session / 'chunks').mkdir()
    (session / 'CURRENT').write_text(json.dumps({'generation': '0001'}))
    (session / 'generations/0001/manifest.json').write_text(json.dumps({'checkpoint': {'chunks': ['capture']}}))
    (session / 'chunks/capture.json').write_text((FIXTURE / 'messages.json').read_text())
    (session / 'meta.json').write_text(json.dumps({'session_id': 'id-1', 'origin_directory': str(repo)}))
    old = time.time() - 3600
    os.utime(session / 'CURRENT', (old, old))
    env = {'VIBE_HOME': str(tmp_path / 'vibe'), 'TOKENECONOMIZER_HOME': str(tmp_path / 'state'),
           'TE_MICROSKILLS': 'envfacts', 'TE_LOOPGUARD': 'off', 'TE_TOOLPRUNE': 'off'}
    ctx = LiveContext.build(Vibe(), str(repo), env)
    result = history.run(ctx)
    assert result['imported'] == 1, result
    assert len(ctx.store.read_lines('ledger.jsonl')) == 1
    assert history.plan(ctx)['skipped']['already_folded'] == 1
