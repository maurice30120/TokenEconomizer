"""Vibe lane: exports, cost basis, isolation, native hooks and real runner selection."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from te_harness import vibe, webbench
from tokeneconomizer import api_pricing, pricing

MODEL = 'deepseek-v4-1-flash-1017'


def exported(**overrides):
    return dict({'outcome': 'finished', 'steps': 1, 'usage': {
        'input_tokens': 7831, 'cached_input_tokens': 7808, 'output_tokens': 3,
        'total_tokens': 7834}}, **overrides)


def test_export_prices_the_actual_cached_breakdown_and_preserves_no_vendor_charge():
    row = vibe.export_usage(exported(), MODEL)
    assert row['input_tokens'] == 23 and row['cache_read_input_tokens'] == 7808
    assert row['cost_usd_vendor'] is None
    assert row['tokens_total'] == 7834 and row['num_turns'] == 1
    assert row['api_cost_estimate']['usd'] == pytest.approx((23*.3 + 7808*.007 + 3*1.2)/1e6)
    assert pricing.effective_tokens(dict(row, model=MODEL)) * .3/1e6 == pytest.approx(
        row['api_cost_estimate']['usd'])


def test_cache_writes_travel_on_their_own_field_and_never_shrink_fresh_input():
    """Vibe reports a write beside `input_tokens`, so mapping it must not subtract."""
    row = vibe.export_usage(exported(usage={
        'input_tokens': 100, 'cached_input_tokens': 40, 'cache_write_tokens': 25,
        'output_tokens': 3, 'total_tokens': 103}), MODEL)
    assert row['input_tokens'] == 60 and row['cache_read_input_tokens'] == 40
    assert row['cache_creation_input_tokens'] == 25
    # The published tariff has no cache-write line, so the dollar figure stays absent
    # rather than billing the writes at nothing.
    assert row['api_cost_estimate'] is None
    assert pricing.effective_tokens(dict(row, model=MODEL)) == pytest.approx(
        60 + 40 * (.007 / .30) + 3 * 4.0)


def test_an_export_without_the_cache_write_field_prices_as_it_does_today():
    without = vibe.export_usage(exported(), MODEL)
    explicit_zero = vibe.export_usage(exported(usage=dict(exported()['usage'],
                                                         cache_write_tokens=0)), MODEL)
    assert without['cache_creation_input_tokens'] == 0
    assert explicit_zero['cache_creation_input_tokens'] == 0
    assert explicit_zero['api_cost_estimate'] == without['api_cost_estimate']


@pytest.mark.parametrize('data', [
    exported(usage=None), exported(usage={'input_tokens': 0, 'cached_input_tokens': 0,
                                         'output_tokens': 0, 'total_tokens': 0}),
    exported(usage={'input_tokens': 5, 'cached_input_tokens': 11,
                    'output_tokens': 3, 'total_tokens': 8}),
    exported(usage=dict(exported()['usage'], cache_write_tokens=-1)),
    exported(usage=dict(exported()['usage'], cache_write_tokens=True)),
    exported(subagents=[{'usage': {'input_tokens': 100}}]),
])
def test_unaccounted_exports_are_refused_instead_of_filing_cheap_rows(data):
    with pytest.raises(RuntimeError):
        vibe.export_usage(data, MODEL)


def test_model_and_config_pin_the_requested_provider_and_never_copy_operator_state(tmp_path, monkeypatch):
    import tomllib
    assert vibe.normalize_model('mistral/' + MODEL) == MODEL
    with pytest.raises(RuntimeError):
        vibe.normalize_model('openrouter/' + MODEL)
    home = tmp_path / 'vibe'
    vibe.write_config(home, MODEL)
    cfg = tomllib.loads((home / 'config.toml').read_text())
    assert cfg['models'][0]['name'] == MODEL
    assert cfg['providers'][0]['api_base'] == 'https://api.mistral.ai/v1'
    assert cfg['providers'][0]['backend'] == 'mistral'
    assert cfg['models'][0]['cached_input_price'] == .007
    monkeypatch.setenv('VIBE_CWD', '/operator/workspace')
    monkeypatch.setenv('VIBE_HOME', '/operator/vibe')
    env = vibe.run_env(home)
    assert env['VIBE_HOME'] == str(home) and 'VIBE_CWD' not in env
    assert env['HOME'] != os.environ.get('HOME')
    assert not (home / 'plugins').exists()


def test_optimizer_is_tool_denied_and_uses_the_same_model():
    argv = vibe.build_argv('go', binary='vibe', model=MODEL, output_dir='/output', timeout=60,
                           no_tools=True)
    assert argv[argv.index('--model') + 1] == MODEL
    assert argv[argv.index('--disabled-tools') + 1] == 'read_file'
    assert '--auto-approve' not in argv
    assert '--time-limit' in argv and '--output-dir' in argv


def test_baseline_accepts_the_drivers_absent_tool_mask():
    argv = vibe.build_argv('go', binary='vibe', model=MODEL, output_dir='/output', timeout=60,
                           exclude_tools=None)
    assert '--auto-approve' in argv
    assert 'web_fetch' in argv


def test_native_pre_tool_hook_refuses_answer_keys_and_post_tool_delivers_knowledge(tmp_path):
    from te_bench.knowledge_channel import KnowledgeChannel
    hook = Path(webbench.net_guard.__file__).with_name('vibe_hook.py')
    done = subprocess.run([sys.executable, str(hook)], input=json.dumps({
        'hook_event_name': 'pre_tool', 'tool_name': 'file_system.bash',
        'tool_input': {'command': 'curl https://github.com/bytedance/web-bench'}}),
        capture_output=True, text=True, timeout=10)
    assert json.loads(done.stdout)['decision'] == 'deny'
    calls = []

    def after(tool, args, output, **kwargs):
        calls.append((tool, args, output, kwargs))
        return 'Complete Knowledge block'

    with KnowledgeChannel(after, 'vibe') as channel:
        done = subprocess.run([sys.executable, str(hook)], input=json.dumps({
            'hook_event_name': 'post_tool', 'cwd': str(tmp_path), 'tool_name': 'read_file',
            'tool_input': {'path': 'src.ts'}, 'tool_output': {'content': 'observed source'}}),
            env=dict(os.environ, TE_VIBE_KNOWLEDGE_SOCKET=channel.path),
            capture_output=True, text=True, timeout=10)
    assert json.loads(done.stdout)['hook_specific_output']['additional_context'] == 'Complete Knowledge block'
    assert calls[0][2] == 'observed source'


def test_vibe_factory_and_unsupported_arms_do_not_fall_back_to_claude(tmp_path, monkeypatch):
    monkeypatch.setattr(vibe, 'require_install', lambda: ('vibe', 'vibe 3.2.1'))
    monkeypatch.setattr(vibe, 'resolve_api_key', lambda binary: 'test-key')
    runner = webbench.make_runner(agent='vibe', model='mistral/' + MODEL, repo=str(tmp_path))
    assert isinstance(runner, webbench.VibeWebBenchRunner)
    assert runner.routing_base == vibe.ENDPOINT and runner.optimizer_model == MODEL
    import inspect
    assert 'knowledge_after_tool' in inspect.signature(runner.run_task).parameters
    with pytest.raises(RuntimeError, match='not implemented'):
        runner.run_task({}, arm='trimech-web')
    with pytest.raises(RuntimeError, match='scaffold'):
        webbench.make_runner(agent='vibe', model=MODEL, repo=str(tmp_path), scaffold='rtk')


def test_aggregation_keeps_sourced_estimates_separate_and_charges_optimizer_overhead(tmp_path):
    path = Path(__file__).parents[1] / 'scripts/aggregate.py'
    spec = importlib.util.spec_from_file_location('vibe_aggregate', path)
    aggregate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(aggregate)
    run = tmp_path / 'inject-only/calculator_s0/run'
    run.mkdir(parents=True)
    row = dict(vibe.export_usage(exported(), MODEL), agent='vibe', model=MODEL,
               optimizer_tokens=100, instance='task-0', resolved=True)
    (run / 'row.json').write_text(json.dumps(row))
    got = aggregate.collect(str(tmp_path), ['inject-only'])[0]
    assert got['cost_usd'] == '' and got['vendor_cost_missing'] is False
    assert got['api_estimated_overhead_usd'] == pytest.approx(100*.3/1e6)
    assert got['api_estimated_total_usd'] == pytest.approx(
        row['api_cost_estimate']['usd'] + 100*.3/1e6)
    assert got['api_price_source'] == api_pricing.SOURCE
    summary = aggregate.summarize([got])
    assert next(iter(summary.values()))['api_cost'] == pytest.approx(row['api_cost_estimate']['usd'])


@pytest.mark.parametrize('attested', [False, True])
def test_knowledge_fold_reads_native_vibe_evidence_instead_of_the_converted_trace(tmp_path, attested):
    from fixtures import unified_session
    from tests.test_knowledge_vibe import read_session, OBSERVED
    from te_bench.arms import ARMS
    from te_bench.facade import Economizer
    from tokeneconomizer.trace.vibe import to_claude

    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'source.txt').write_text(OBSERVED)
    entries, effects = read_session(workspace)
    native = unified_session(tmp_path / 'native', entries, effects, cwd=str(workspace))
    run = tmp_path / 'run'
    run.mkdir()
    to_claude(str(native), str(run / 'transcript.jsonl'))
    econ = Economizer(ARMS['knowledge-only'].cfg(), agent='vibe', repo='calculator',
                     results_root=str(tmp_path / 'series'), fresh=True,
                     runner=lambda *args: ('{"facts":[]}', 1))
    task = {'instance_id': 'task-1'}
    econ.injection_prefix(task)
    hook = econ.run_kwargs(task)['knowledge_after_tool']
    if attested:
        hook.attests_attempts()
        hook.attest_attempt(attempt_id='task-1#attempt1', index=1, root=str(workspace),
                            transcript=str(native))
    econ.after_task(task, {'knowledge_workspace': str(workspace),
                           'knowledge_observed_transcript': str(native)}, str(run), {'resolved': True})
    assert econ.knowledge.knowledge.digest.retained()


@pytest.mark.parametrize('fault, reason', [
    ('missing', 'native-transcript-lost'),
    ('index', 'unreadable Vibe session'),
    ('projection', 'unreadable Vibe session'),
    ('origin', 'session origin'),
    ('no-read', None),
])
def test_attested_vibe_transcript_diagnostics_stop_before_proposing(tmp_path, fault, reason):
    from fixtures import unified_session
    from tests.test_knowledge_vibe import OBSERVED, message, read_session
    from te_bench.arms import ARMS
    from te_bench.facade import Economizer

    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'source.txt').write_text(OBSERVED)
    native_path = tmp_path / 'native'
    if fault != 'missing':
        entries, effects = read_session(workspace)
        if fault == 'no-read':
            entries = [message('user', [{'type': 'text', 'text': 'A question with no read'}])]
            effects = []
        cwd = tmp_path / 'other-workspace' if fault == 'origin' else workspace
        unified_session(native_path, entries, effects, cwd=str(cwd))
        if fault == 'index':
            (native_path / 'CURRENT').write_text('invalid JSON')
        if fault == 'projection':
            (native_path / 'chunks' / 'projection.json').write_text('invalid JSON')
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'transcript.jsonl').write_text('')
    calls = []

    def propose(*args):
        calls.append(args)
        return '{"facts":[]}', 0

    econ = Economizer(ARMS['knowledge-only'].cfg(), agent='vibe', repo='calculator',
                     results_root=str(tmp_path / 'series'), fresh=True, runner=propose)
    task = {'instance_id': 'task-1'}
    econ.injection_prefix(task)
    hook = econ.run_kwargs(task)['knowledge_after_tool']
    hook.attests_attempts()
    hook.attest_attempt(attempt_id='task-1#attempt1', index=1, root=str(workspace),
                        transcript=str(native_path))
    row = {'resolved': True}
    if reason:
        with pytest.raises(RuntimeError, match=reason):
            econ.after_task(task, {}, str(run), row)
        assert not calls
    else:
        econ.after_task(task, {}, str(run), row)
        assert not econ.knowledge.knowledge.digest.retained()
        assert 'skipped' not in row['knowledge']
