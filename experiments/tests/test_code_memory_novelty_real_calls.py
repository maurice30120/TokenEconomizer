"""Offline tests for the real-call driver; subprocess is never allowed to run here."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_real_calls as C


def test_response_validation_refuses_malformed_and_missing_lists():
    assert C.valid_response('{"extractors": [], "facts": []}') is True
    assert C.valid_response('{"facts": []}') is False
    assert C.valid_response('not json') is False
    assert C.valid_response('{"extractors": [], "facts": [], "extra": 1}') is True


def test_command_matches_sidecall_tools_and_never_resumes():
    command = C.build_command(Path('/tmp/prompt.txt'), Path('/tmp/work'), Path('/tmp/export'),
                              model='model-x', max_price=0.25, max_tokens=12000,
                              time_limit=120, thinking='off')

    assert '--resume' not in command
    assert command[command.index('--enabled-tools') + 1] == 'read_file'
    assert command[command.index('--disabled-tools') + 1] == 'read_file'
    assert command[command.index('--thinking') + 1] == 'off'
    assert command[command.index('--model') + 1] == 'model-x'


def test_session_context_uses_exported_retention_evidence(tmp_path):
    session = tmp_path / 'export' / 'session'
    session.mkdir(parents=True)
    (tmp_path / 'export' / 'export.json').write_text(json.dumps({
        'session_id': 'new-session', 'usage': {'input_tokens': 10, 'output_tokens': 2,
                                               'total_tokens': 12}, 'cost_usd': 0.0,
    }), encoding='utf-8')
    (session / 'meta.json').write_text(json.dumps({
        'session_id': 'new-session', 'earlier_session_ids': ['prior-session'],
        'parent_session_id': None, 'context_tokens': 12,
    }), encoding='utf-8')
    (session / 'context-breakdown.json').write_text(json.dumps({
        'system': 5, 'tools': 2, 'conversation': 5,
    }), encoding='utf-8')

    context = C.session_context(tmp_path / 'export')

    assert context['session_id'] == 'new-session'
    assert context['earlier_session_ids'] == ['prior-session']
    assert context['prior_context_present'] is True
    assert context['conversation_context_tokens'] == 5
    assert context['usage']['total_tokens'] == 12


def test_deadline_refusal_is_recorded_and_never_calls_subprocess(tmp_path, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError('subprocess must not run after the deadline')

    monkeypatch.setattr(C.subprocess, 'run', forbidden)
    responder = C.RealResponder('pure_reread', 'witness', tmp_path, tmp_path / 'scratch',
                                deadline=0, budget_usd=2.0, started=10.0, now=lambda: 11.0,
                                model='model-x', max_price=0.25, max_tokens=1000,
                                time_limit=30, thinking='off')

    with pytest.raises(C.CallRefused):
        responder('prompt', 0)

    rows = [json.loads(line) for line in (tmp_path / 'calls.jsonl').read_text().splitlines()]
    assert rows[0]['status'] == 'not-run-deadline'
    assert rows[0]['raw_response'] is None
    assert rows[0]['prompt_sha256'] == C.sha('prompt')


def test_invalid_model_text_is_recorded_and_raised(tmp_path, monkeypatch):
    export = tmp_path / 'scratch' / 'unused'
    monkeypatch.setattr(C.subprocess, 'run', lambda *args, **kwargs: C.subprocess.CompletedProcess(
        args=args, returncode=0, stdout='not json', stderr=''))
    monkeypatch.setattr(C, 'session_context', lambda _path: {'session_id': 's', 'usage': {}})
    responder = C.RealResponder('pure_reread', 'witness', tmp_path, tmp_path / 'scratch',
                                deadline=100, budget_usd=2.0, started=0.0, now=lambda: 1.0,
                                model='model-x', max_price=0.25, max_tokens=1000,
                                time_limit=30, thinking='off')

    with pytest.raises(C.InvalidResponse):
        responder('{"extractors": [], "facts": []}', 0)

    row = json.loads((tmp_path / 'calls.jsonl').read_text().splitlines()[0])
    assert row['status'] == 'invalid-response'
    assert row['raw_response'] == 'not json'
    assert row['response_sha256'] == C.sha('not json')


def test_product_mode_preserves_invalid_record_but_returns_text_to_the_product_fold(tmp_path, monkeypatch):
    monkeypatch.setattr(C.subprocess, 'run', lambda *args, **kwargs: C.subprocess.CompletedProcess(
        args=args, returncode=0, stdout='not json', stderr=''))
    monkeypatch.setattr(C, 'session_context', lambda _path: {
        'session_id': 's', 'usage': {}, 'cost_usd': 0.0})
    responder = C.RealResponder('pure_reread', 'off', tmp_path, tmp_path / 'scratch',
                                deadline=100, budget_usd=2.0, started=0.0, now=lambda: 1.0,
                                response_validator=lambda _raw: False, raise_on_invalid=False)

    assert responder('prompt', 0) == 'not json'
    row = json.loads((tmp_path / 'calls.jsonl').read_text().splitlines()[0])
    assert row['status'] == 'invalid-response'
    assert row['raw_response'] == 'not json'


def test_nonzero_exit_is_failed_even_with_invalid_raw_in_product_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(C.subprocess, 'run', lambda *args, **kwargs: C.subprocess.CompletedProcess(
        args=args, returncode=2, stdout='not json', stderr='failed'))
    monkeypatch.setattr(C, 'session_context', lambda _path: {
        'session_id': 's', 'usage': {}, 'cost_usd': 0.0})
    responder = C.RealResponder('pure_reread', 'off', tmp_path, tmp_path / 'scratch',
                                deadline=100, budget_usd=2.0, started=0.0, now=lambda: 1.0,
                                response_validator=lambda _raw: False, raise_on_invalid=False)

    with pytest.raises(RuntimeError, match='real-call-failed:2'):
        responder('prompt', 0)
    row = json.loads((tmp_path / 'calls.jsonl').read_text().splitlines()[0])
    assert row['status'] == 'failed'
    assert row['raw_response'] == 'not json'


def test_missing_cost_stops_subsequent_calls_and_bounds_timeout(tmp_path, monkeypatch):
    timeouts = []

    def run(*args, **kwargs):
        timeouts.append(kwargs['timeout'])
        return C.subprocess.CompletedProcess(args=args, returncode=0,
                                             stdout='{"extractors": [], "facts": []}', stderr='')

    monkeypatch.setattr(C.subprocess, 'run', run)
    responder = C.RealResponder('pure_reread', 'witness', tmp_path, tmp_path / 'scratch',
                                deadline=10, budget_usd=2, started=0, now=lambda: 7,
                                time_limit=30)
    responder('prompt', 0)
    assert responder.refused == 'unknown-cost'
    with pytest.raises(C.CallRefused, match='unknown-cost'):
        responder('prompt', 1)
    assert timeouts == [3]
    rows = [json.loads(line) for line in (tmp_path / 'calls.jsonl').read_text().splitlines()]
    assert rows[0]['spent_usd'] is None
    assert rows[1]['status'] == 'not-run-unknown-cost'


def test_main_carries_budget_between_arms(tmp_path, monkeypatch):
    monkeypatch.setattr(C, 'EXPERIMENTS', tmp_path)
    monkeypatch.setattr(C.R, 'SCENARIOS', ('pure_reread',))
    monkeypatch.setattr(C.R, 'ARMS', ('witness', 'novelty'))
    monkeypatch.setattr(C.R, 'build_sessions', lambda *_args: [])
    seen = []

    def run_arm(_sessions, *, policy, cadence, responder):
        seen.append(responder.spent_usd)
        responder.spent_usd += 0.25
        return {}

    monkeypatch.setattr(C.S, 'run_arm', run_arm)
    monkeypatch.setattr(C, 'result_document', lambda _result: {'calls': [], 'stock': []})
    assert C.main(['--out', str(tmp_path / 'out')]) == 0
    assert seen == [0.0, 0.25]


def test_result_document_maps_each_call_to_its_tick_and_preserves_provenance(tmp_path):
    import code_memory_novelty_real_scenarios as R
    import code_memory_symbol_repetition as S

    sessions = R.build_sessions('pure_reread', tmp_path / 'fixtures')
    result = S.run_arm(sessions, policy='novelty', cadence=R.CADENCE,
                       responder=lambda _prompt, _index: S.EMPTY_RESPONSE)

    document = C.result_document(result)

    assert [call['fold'] for call in document['calls']] == [2, 5, 8]
    assert [call['kind'] for call in document['calls']] == ['shared', 'native', 'native']
    assert [call['prompt_sha256'] for call in document['calls']] == [
        call['sha256'] for call in result['runner'].calls]
    assert document['public']['summary']['response_provenance'] == 'external-responder'
    assert all('prompt' not in call and 'raw_response' not in call
               for call in document['calls'])
