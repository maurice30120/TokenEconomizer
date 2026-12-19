import copy
import importlib.util
import json
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    'vibe_toolprune_local', Path(__file__).parent / 'drivers' / 'vibe_toolprune_local.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


SEARCH_RESULT = '''---
mode: best_match
relevantFunctionCount: 2
---

# Best Matching Tool Candidates

1. mcp_fixture.alpha - 19.1
2. mcp_fixture.beta - 19.1
'''
DETAILS_RESULT = '''---
mode: details
loadedFunctionCount: 2
---'''


def test_mcp_script_searches_details_then_calls_both_tools():
    delta, reason = driver.mcp_script({'messages': []})
    assert reason == 'tool_calls'
    assert delta['tool_calls'][0]['function']['name'] == 'search_tool_functions'
    assert json.loads(delta['tool_calls'][0]['function']['arguments'])['mode'] == 'best_match'

    delta, reason = driver.mcp_script({'messages': [
        {'role': 'tool', 'tool_call_id': 'call_search', 'content': SEARCH_RESULT}]})
    assert reason == 'tool_calls'
    arguments = json.loads(delta['tool_calls'][0]['function']['arguments'])
    assert arguments == {'mode': 'details',
                         'functions': ['mcp_fixture.alpha', 'mcp_fixture.beta']}

    delta, reason = driver.mcp_script({'messages': [
        {'role': 'tool', 'tool_call_id': 'call_search', 'content': SEARCH_RESULT},
        {'role': 'tool', 'tool_call_id': 'call_details', 'content': DETAILS_RESULT}]})
    assert reason == 'tool_calls'
    assert delta['tool_calls'][0]['function']['name'] == 'run_typescript'
    assert delta['tool_calls'][0]['id'] == 'call_mcp'

    delta, reason = driver.mcp_script({'messages': [
        {'role': 'tool', 'tool_call_id': 'call_mcp', 'content': '{}'}]})
    assert reason == 'stop'
    assert delta.get('content') and not delta.get('tool_calls')


def test_mcp_script_still_tests_execution_when_search_is_empty():
    delta, reason = driver.mcp_script({'messages': [
        {'role': 'tool', 'tool_call_id': 'call_search', 'content': 'No matching tool functions found.'}]})
    assert reason == 'tool_calls'
    assert delta['tool_calls'][0]['function']['name'] == 'run_typescript'
    assert delta['tool_calls'][0]['id'] == 'call_mcp'


def test_bash_script_calls_then_stops():
    delta, reason = driver.bash_script({'messages': []})
    assert reason == 'tool_calls'
    assert delta['tool_calls'][0]['function']['name'] == 'bash'
    delta, reason = driver.bash_script({'messages': [
        {'role': 'tool', 'tool_call_id': 'call_bash', 'content': '{}'}]})
    assert reason == 'stop'


def test_statuses_distinguish_execution_denial_and_unavailability():
    denied = json.dumps({'result': {'type': 'error', 'error': {'name': 'tool_denied'}}})
    executed = json.dumps({'returncode': 0, 'stdout': 'capability-probe'})
    assert driver.bash_status(denied) == 'denied'
    assert driver.bash_status(executed) == 'executed'
    assert driver.bash_status(None) == 'not_called'
    assert driver.mcp_status(json.dumps({
        'alpha': 'alpha-ok',
        'beta': {'name': 'TypeError', 'message': 'not a function'},
    })) == {'alpha': 'executed', 'beta': 'unavailable'}


def test_summarize_reads_each_tool_result_once():
    requests = [
        {'tools': [{'function': {'name': 'bash'}}], 'messages': []},
        {'tools': [{'function': {'name': 'bash'}}], 'messages': [
            {'role': 'tool', 'tool_call_id': 'call_search', 'content': SEARCH_RESULT}]},
        {'tools': [{'function': {'name': 'bash'}}], 'messages': [
            {'role': 'tool', 'tool_call_id': 'call_search', 'content': SEARCH_RESULT},
            {'role': 'tool', 'tool_call_id': 'call_details', 'content': DETAILS_RESULT}]},
    ]
    summary = driver.summarize(requests)
    assert summary['search_names'] == ['mcp_fixture.alpha', 'mcp_fixture.beta']
    assert summary['details_count'] == 2
    assert len(summary['tool_results']) == 2


def test_case_config_places_root_and_server_settings_and_restores(tmp_path):
    case = driver.Case(tmp_path, 12345, mcp=True, plugin=True)
    case.write_config('disabled_tools = ["bash"]\n', 'disabled_tools = ["alpha"]\n')
    config = (case.home / 'config.toml').read_text()
    assert config.index('disabled_tools = ["bash"]') < config.index('[[providers]]')
    server = config.split('[[mcp_servers]]', 1)[1]
    assert 'name = "fixture"' in server
    assert 'disabled_tools = ["alpha"]' in server
    manifest = json.loads((case.home / 'plugins' / 'fixture-plugin' / 'plugin.json').read_text())
    overrides = manifest['extensions']['ai.mistral.vibe']['toolOverrides']
    assert overrides['fixture/alpha']['exposure'] == 'direct_and_programmatic'

    case.write_config()
    restored = (case.home / 'config.toml').read_text()
    assert 'disabled_tools' not in restored
    assert restored.startswith('enable_connectors = false\n')


def test_signature_compares_restored_runs():
    run = {
        'request_tools': [['bash', 'search_tool_functions']],
        'direct_fixture_tools': [],
        'bash': 'executed',
        'search_names': ['mcp_fixture.beta', 'mcp_fixture.alpha'],
        'details_count': 2,
        'mcp_execution': {'alpha': 'executed', 'beta': 'executed'},
    }
    restored = copy.deepcopy(run)
    restored['search_names'].reverse()
    assert driver.signature(run) == driver.signature(restored)
    restored['bash'] = 'denied'
    assert driver.signature(run) != driver.signature(restored)
