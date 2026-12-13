"""Vibe lane: exports, cost basis, isolation, native hooks and real runner selection."""
import csv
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


def test_the_local_pilot_endpoint_override_moves_one_line_and_only_when_it_is_set(tmp_path,
                                                                                monkeypatch):
    """`TE_VIBE_API_BASE` is the local pilot's one seam (#93 step 3).

    The pilot drives the REAL Vibe CLI against a scripted provider on loopback, so it must be
    able to point the isolated config at it -- and nothing else may move: unset (or blank),
    the file is byte-identical to the pinned Mistral endpoint every benchmark row is stated
    against, and set, only the `api_base` line differs.
    """
    import tomllib
    home = tmp_path / 'vibe'
    vibe.write_config(home, MODEL)
    baseline = (home / 'config.toml').read_text()
    assert tomllib.loads(baseline)['providers'][0]['api_base'] == vibe.ENDPOINT

    monkeypatch.setenv('TE_VIBE_API_BASE', 'http://127.0.0.1:8123/v1')
    assert vibe.api_base() == 'http://127.0.0.1:8123/v1'
    vibe.write_config(home, MODEL)
    overridden = (home / 'config.toml').read_text()
    assert tomllib.loads(overridden)['providers'][0]['api_base'] == 'http://127.0.0.1:8123/v1'
    assert overridden.replace('http://127.0.0.1:8123/v1', vibe.ENDPOINT) == baseline

    monkeypatch.setenv('TE_VIBE_API_BASE', '   ')
    assert vibe.api_base() == vibe.ENDPOINT
    vibe.write_config(home, MODEL)
    assert (home / 'config.toml').read_text() == baseline


def test_the_runner_records_the_endpoint_it_actually_wrote(tmp_path, monkeypatch):
    """A pilot row must not claim to have routed to Mistral while it talked to loopback."""
    monkeypatch.setattr(vibe, 'require_install', lambda: ('vibe', 'vibe 3.2.1'))
    monkeypatch.setattr(vibe, 'resolve_api_key', lambda binary: 'test-key')
    monkeypatch.setenv('TE_VIBE_API_BASE', 'http://127.0.0.1:8123/v1')
    runner = webbench.make_runner(agent='vibe', model=MODEL, repo=str(tmp_path))
    assert runner.routing_base == 'http://127.0.0.1:8123/v1'
    monkeypatch.delenv('TE_VIBE_API_BASE')
    runner = webbench.make_runner(agent='vibe', model=MODEL, repo=str(tmp_path))
    assert runner.routing_base == vibe.ENDPOINT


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


def test_a_vibe_row_keeps_its_agent_and_duration_so_the_generic_dollar_basis_stays_out(tmp_path):
    """`agent` and the duration must survive `_row_from`, or the Vibe cell mis-reports.

    `summarize()` suppresses the generic per-token dollar basis for the Vibe lane -- its
    dollars are an API reference estimate, not a vendor invoice -- and it recognises the
    lane by `agent`. The normaliser used to drop `agent`, so every Vibe cell carried the
    generic figure beside its own sourced estimate. The duration had the same defect from
    the other side: the runners write `wall_s` and the column read a name nothing writes.
    Other agents keep both, as they always did.
    """
    path = Path(__file__).parents[1] / 'scripts/aggregate.py'
    spec = importlib.util.spec_from_file_location('vibe_aggregate', path)
    aggregate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(aggregate)

    def write(arm, instance, **row):
        run = tmp_path / arm / 'calculator_s0' / f'20260916T000000Z__000__hit__{instance}__'
        run.mkdir(parents=True)
        (run / 'row.json').write_text(json.dumps(
            dict({'instance': instance, 'seed': 0, 'resolved': True, 'num_turns': 1}, **row)))

    vibe_row = vibe.export_usage(exported(), MODEL)
    write('inject-only', 'task-0', wall_s=12.5,
          **dict(vibe_row, agent='vibe', model=MODEL, optimizer_tokens=0))
    write('inject-only', 'task-1', wall_s=0.0, wall_clock_s=None,
          **dict(vibe_row, agent='vibe', model=MODEL, optimizer_tokens=0))
    write('baseline', 'task-0', agent='claude', model='claude-opus-4.8', wall_s=3.0,
          cost_usd_vendor=1.25, tokens_total=1000, input_tokens=10, output_tokens=100,
          cache_read_input_tokens=800, cache_creation_input_tokens=90)

    old = sys.argv
    sys.argv = ['aggregate.py', str(tmp_path)]
    try:
        aggregate.main()
    finally:
        sys.argv = old

    with open(tmp_path / 'index' / 'all_rows.csv') as f:
        rows = {(r['arm'], r['instance']): r for r in csv.DictReader(f)}
    assert rows[('inject-only', 'task-0')]['agent'] == 'vibe'
    assert rows[('inject-only', 'task-0')]['wall_clock_s'] == '12.5'
    assert rows[('inject-only', 'task-1')]['wall_clock_s'] == '0.0', \
        'an exact zero is a measured duration, not an absence'
    assert rows[('baseline', 'task-0')]['agent'] == 'claude'
    assert rows[('baseline', 'task-0')]['wall_clock_s'] == '3.0'

    with open(tmp_path / 'index' / 'summary_by_cell.csv') as f:
        cells = {(r['arm'], r['repo'], r['seed']): r for r in csv.DictReader(f)}
    vid = cells[('inject-only', 'calculator', '0')]
    assert vid['sum_cost_usd'] == '' and vid['mean_cost_usd'] == ''
    assert float(vid['sum_api_estimated_cost_usd']) == pytest.approx(
        2 * vibe_row['api_cost_estimate']['usd'])
    assert float(vid['sum_api_estimated_total_usd']) == pytest.approx(
        2 * vibe_row['api_cost_estimate']['usd'])
    other = cells[('baseline', 'calculator', '0')]
    assert float(other['sum_cost_usd']) > 0 and other['mean_cost_usd'] != ''
    assert other['sum_api_estimated_total_usd'] == ''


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


def test_the_series_folds_under_the_representation_its_configuration_names(tmp_path):
    """The benchmark lane selects A, B or C in its CONFIG, and the harness builds that config
    object directly (the arm tables' `KnowledgeConfig(**KNOWLEDGE)`), so the field is where a
    run states the representation: `KnowledgeConfig.variant`, never a class attribute a caller
    reaches into the stage to flip.

    One recorded Vibe session whose shell printed a whole declaration, folded by two series that
    differ only in that field: with no variant named the reference keeps nothing of it, and with
    C named the same session becomes the symbolic observation the lane collected -- the
    declaration's own text, proved as the symbol, covering only the lines the shell printed.
    """
    from fixtures import unified_session
    from te_bench.facade import Economizer
    from tests.test_knowledge_recovery import (BETA, COMMAND, SOURCE, bash_effect,
                                               post_tool, session_entries)
    from tokeneconomizer.config import EconomizerConfig, KnowledgeConfig

    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'source.py').write_text(SOURCE)
    printed = bash_effect('call_1', COMMAND, BETA + '\n')
    native = unified_session(tmp_path / 'native', session_entries(COMMAND), [printed],
                             cwd=str(workspace))
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'transcript.jsonl').write_text('')

    def excerpts(**knowledge):
        """The whole catalogue one series' fold leaves, under the representation its config names."""
        def propose(*_args, **_kwargs):
            return '{"extractors": [], "facts": []}', 0
        econ = Economizer(EconomizerConfig(knowledge=KnowledgeConfig(
            enabled=True, propose_every=5, **knowledge)),
            agent='vibe', repo='calculator', results_root=str(tmp_path / str(knowledge)),
            fresh=True, runner=propose)
        task = {'instance_id': 'task-1'}
        econ.injection_prefix(task)
        hook = econ.run_kwargs(task)['knowledge_after_tool']
        hook.attests_attempts()
        hook.attest_attempt(attempt_id='task-1#attempt1', index=1, root=str(workspace),
                            transcript=str(native))
        # Since #190 a recovery proves what the hook captured at read time, so the capture the
        # live channel would have taken during the task is taken here, against the tree as it
        # stood then: a series with no capture has nothing of that declaration to keep.
        payload = dict(post_tool(printed, 's0'), cwd=str(workspace))
        hook.record_capture(payload)
        econ.after_task(task, {}, str(run), {'resolved': True})
        return econ.knowledge.knowledge.digest.view()['excerpts']

    assert excerpts() == []                    # nothing selected: the reference, A
    (entry,) = excerpts(variant='C')
    assert (entry['path'], entry['symbols'], entry['text']) == ('source.py', ['beta'], BETA)
    # a name the digest does not know is refused at construction: folding it as A would file
    # a cell as a representation nobody measured
    with pytest.raises(RuntimeError, match='not one of'):
        excerpts(variant='D')


def test_a_container_recorded_origin_is_accepted_when_the_runner_declares_it(tmp_path):
    """A task container mounts the tree at a fixed path, and the CLI records THAT one.

    The recording is not rewritten to agree with the host: the runner declares the container
    root it handed the agent, and the fold accepts it beside the host root the attempt really
    ran in (ADR-0008). The `origin` case above pins the other half: without the declaration,
    the same recording is still refused.
    """
    from fixtures import unified_session
    from tests.test_knowledge_vibe import OBSERVED, read_session
    from te_bench.arms import ARMS
    from te_bench.facade import Economizer

    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'source.txt').write_text(OBSERVED)
    native_path = tmp_path / 'native'
    entries, effects = read_session(workspace)
    unified_session(native_path, entries, effects, cwd='/testbed')
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'transcript.jsonl').write_text('')

    def propose(*args):
        return '{"facts":[]}', 0

    econ = Economizer(ARMS['knowledge-only'].cfg(), agent='vibe', repo='calculator',
                      results_root=str(tmp_path / 'series'), fresh=True, runner=propose)
    task = {'instance_id': 'task-1'}
    econ.injection_prefix(task)
    hook = econ.run_kwargs(task)['knowledge_after_tool']
    hook.attests_attempts()
    hook.attest_attempt(attempt_id='task-1#attempt1', index=1, root=str(workspace),
                        transcript=str(native_path), container_root='/testbed')
    row = {'resolved': True}
    econ.after_task(task, {}, str(run), row)
    # The fold ran on the recording: it read the session and absorbed what it saw.
    assert 'skipped' not in row['knowledge']
    assert econ.knowledge.knowledge.digest.retained()


def test_a_store_holding_two_sessions_is_refused_rather_than_picked(tmp_path):
    """"This attempt's recording" must be one recording; two would make the fold a guess."""
    from fixtures import unified_session
    from tests.test_knowledge_vibe import OBSERVED, read_session
    from te_bench.arms import ARMS
    from te_bench.facade import Economizer

    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'source.txt').write_text(OBSERVED)
    store = tmp_path / 'native'
    entries, effects = read_session(workspace)
    unified_session(store / 'first', entries, effects, cwd=str(workspace))
    unified_session(store / 'second', entries, effects, cwd=str(workspace))
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'transcript.jsonl').write_text('')

    def propose(*args):
        return '{"facts":[]}', 0

    econ = Economizer(ARMS['knowledge-only'].cfg(), agent='vibe', repo='calculator',
                      results_root=str(tmp_path / 'series'), fresh=True, runner=propose)
    task = {'instance_id': 'task-1'}
    econ.injection_prefix(task)
    hook = econ.run_kwargs(task)['knowledge_after_tool']
    hook.attests_attempts()
    hook.attest_attempt(attempt_id='task-1#attempt1', index=1, root=str(workspace),
                        transcript=str(store))
    with pytest.raises(RuntimeError, match='native-transcript-lost'):
        econ.after_task(task, {}, str(run), {'resolved': True})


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
