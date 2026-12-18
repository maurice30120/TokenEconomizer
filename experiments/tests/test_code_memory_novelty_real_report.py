"""Offline tests for provenance audit and report rendering."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_real_report as R


def _write_export(root, *, model='m', thinking='off', temperature=1.0, session='s1'):
    root.mkdir(parents=True)
    (root / 'export.json').write_text(json.dumps({
        'session_id': session, 'vibe_version': '3.2.4', 'cost_usd': 0.0,
        'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12},
        'limits': {'max_turns': 1},
        'config': {'active_model': model, 'models': {model: {
            'alias': model, 'thinking': thinking, 'temperature': temperature, 'seed': None,
        }}},
    }), encoding='utf-8')


def test_model_audit_reads_effective_settings_without_config_secrets(tmp_path):
    _write_export(tmp_path / 'arms' / 's-w' / 'real-calls' / 'call-00')
    _write_export(tmp_path / 'arms' / 's-n' / 'real-calls' / 'call-00',
                  thinking='max', session='s2')

    audit = R.audit_model_settings(tmp_path)

    assert audit['call_count'] == 2
    assert len(audit['unique_settings']) == 2
    assert audit['mismatches']
    assert 'api_key' not in json.dumps(audit)
    assert 'client_key' not in json.dumps(audit)


def test_provenance_audit_verifies_hashes_and_initial_pairing(tmp_path):
    arm = tmp_path / 'arms' / 'pure_reread-witness'
    export = arm / 'real-calls' / 'pure_reread-witness-call-00'
    _write_export(export)
    prompt = 'prompt'
    sent = R.CALL_PREFIX + prompt if hasattr(R, 'CALL_PREFIX') else 'Answer with text only; do not call any tool.\n\n' + prompt
    raw = '{"extractors": [], "facts": []}'
    prompt_path = arm / 'prompts' / 'pure_reread-witness-call-00.txt'
    prompt_path.parent.mkdir(parents=True)
    prompt_path.write_text(sent, encoding='utf-8')
    sha = lambda text: hashlib.sha256(text.encode()).hexdigest()
    record = {'call_index': 0, 'status': 'answered', 'kind': 'shared',
              'prompt_sha256': sha(prompt), 'sent_prompt_sha256': sha(sent),
              'prompt_file': str(prompt_path), 'export_dir': str(export),
              'raw_response': raw, 'response_sha256': sha(raw), 'session_id': 's1',
              'usage': {'total_tokens': 12}}
    (arm / 'calls.jsonl').write_text(json.dumps(record) + '\n', encoding='utf-8')
    (arm / 'arm-result.json').write_text(json.dumps({'calls': [
        {'call_index': 0, 'fold': 2, 'kind': 'shared', 'prompt_sha256': sha(prompt)},
    ]}), encoding='utf-8')

    audit = R.audit_provenance(tmp_path)

    assert audit['errors'] == []
    assert audit['answered_calls'] == 1


def test_provenance_audit_detects_response_hash_mismatch(tmp_path):
    arm = tmp_path / 'arms' / 'pure_reread-witness'
    arm.mkdir(parents=True)
    record = {'call_index': 0, 'status': 'answered', 'kind': 'shared',
              'prompt_sha256': 'a' * 64, 'raw_response': 'raw',
              'response_sha256': 'b' * 64}
    (arm / 'calls.jsonl').write_text(json.dumps(record) + '\n', encoding='utf-8')
    (arm / 'arm-result.json').write_text(json.dumps({'calls': [
        {'call_index': 0, 'fold': 2, 'kind': 'shared', 'prompt_sha256': 'a' * 64},
    ]}), encoding='utf-8')

    audit = R.audit_provenance(tmp_path)

    assert any('response-hash-mismatch' in error for error in audit['errors'])


def test_integrity_failure_forces_defer():
    analysis = {'decision': {'recommended_decision': 'adopt_for_further_validation',
                             'production_adoption': False, 'reasons': []}}

    decision = R.guard_decision(analysis, {'errors': ['bad-hash'], 'mismatches': []})

    assert decision['recommended_decision'] == 'defer'
    assert decision['production_adoption'] is False
    assert 'provenance-audit-failed' in decision['reasons']
