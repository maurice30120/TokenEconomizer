"""API estimates must never masquerade as vendor charges or price partial usage."""
import json

import pytest

from tokeneconomizer import api_pricing
from tokeneconomizer.plugin.hosts import Vibe

MODEL = "deepseek-v4-1-flash-1017"


def test_cached_tokens_are_priced_once_at_the_published_rate():
    usage = dict(input_tokens=23, cache_read_input_tokens=7808,
                 output_tokens=3, cache_creation_input_tokens=0)
    price = api_pricing.estimate(usage, MODEL)
    assert price['usd'] == pytest.approx((23 * .3 + 7808 * .007 + 3 * 1.2) / 1e6)
    assert price['source'].startswith('https://docs.mistral.ai/')
    assert price['verified_on'] == '2026-12-06'


@pytest.mark.parametrize('changes, model', [
    ({'usage_status': 'partial'}, MODEL),
    ({'output_tokens': None}, MODEL),
    ({'cache_read_input_tokens': -1}, MODEL),
    ({'input_tokens': True}, MODEL),
    ({'cache_creation_input_tokens': 1}, MODEL),
    ({}, 'unknown-model'),
])
def test_missing_or_unpriceable_usage_stays_unknown(changes, model):
    usage = dict(input_tokens=23, cache_read_input_tokens=7808,
                 output_tokens=3, cache_creation_input_tokens=0)
    assert api_pricing.estimate(dict(usage, **changes), model) is None


def test_native_session_estimate_uses_recorded_identity_and_rejects_a_model_switch(tmp_path):
    fixture = __import__('pathlib').Path(__file__).parent / 'fixtures/vibe-unified'
    session = tmp_path / 'session'
    (session / 'journal').mkdir(parents=True)
    (session / 'meta.json').write_text(json.dumps({'config': {'model_name': MODEL}}))
    (session / 'listing-summary.json').write_text(json.dumps({
        'entry': {'session': {'tokenUsage': json.loads((fixture / 'usage.json').read_text())}}}))
    journal = (fixture / 'usage-journal.json').read_text()
    (session / 'journal/1.jsonl').write_text(journal)
    usage = Vibe().session_usage(str(session))
    assert usage['cost_usd_vendor'] is None
    assert usage['api_cost_estimate']['usd'] == pytest.approx((20 * .3 + 4 * 1.2) / 1e6)
    (session / 'journal/1.jsonl').write_text(journal + json.dumps({
        'type': 'projection_delta', 'payload': {'session_api': {'agent_config': {
            'completion': {'model': 'different-model'}}}}}) + '\n')
    assert Vibe().session_usage(str(session))['api_cost_estimate'] is None


def test_status_shows_estimate_coverage_without_turning_unknown_sessions_into_zero(
        tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext
    ctx = LiveContext.build(Vibe(), str(tmp_path), {'TOKENECONOMIZER_HOME': str(tmp_path / 'state')})
    ctx.store.append('ledger.jsonl', {'kind': 'session', 'host': 'vibe',
                                    'api_cost_estimate': {'usd': .01}})
    ctx.store.append('ledger.jsonl', {'kind': 'session', 'host': 'vibe'})
    monkeypatch.setattr(cli, '_ctx', lambda args: ctx)
    cli.cmd_status(SimpleNamespace(json=False, explain=False))
    text = capsys.readouterr().out
    assert '$0.01000000' in text and '1/2 sessions priced' in text
    assert 'excludes plugin overhead' in text
    cli.cmd_status(SimpleNamespace(json=True, explain=False))
    status = json.loads(capsys.readouterr().out)['vibe_usage']
    assert status['cost_usd'] is None and status['estimated_cost_usd'] == .01
    assert not status['cost_estimate_complete'] and status['unestimated_sessions'] == 1
