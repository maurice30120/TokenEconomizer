#!/usr/bin/env python3
"""Measure Vibe tool visibility and execution with a loopback scripted provider."""
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import vibe_local as base

PROMPT = 'Capability probe'
MCP_SOURCE = '''import json
import sys
for line in sys.stdin:
    try:
        msg = json.loads(line)
    except Exception:
        continue
    method = msg.get('method')
    ident = msg.get('id')
    if ident is None:
        continue
    if method == 'initialize':
        result = {'protocolVersion': msg.get('params', {}).get('protocolVersion', '2025-03-26'),
                  'capabilities': {'tools': {'listChanged': False}},
                  'serverInfo': {'name': 'fixture', 'version': '1.0.0'}}
    elif method == 'tools/list':
        result = {'tools': [
            {'name': 'alpha', 'description': 'Fixture alpha',
             'inputSchema': {'type': 'object', 'properties': {}}},
            {'name': 'beta', 'description': 'Fixture beta',
             'inputSchema': {'type': 'object', 'properties': {}}},
        ]}
    elif method == 'tools/call':
        name = msg.get('params', {}).get('name')
        result = {'content': [{'type': 'text', 'text': f'{name}-ok'}]}
    elif method == 'ping':
        result = {}
    elif method in ('resources/list', 'prompts/list'):
        result = {method.split('/')[0]: []}
    else:
        result = {}
    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': ident, 'result': result}) + '\\n')
    sys.stdout.flush()
'''
PLUGIN_MANIFEST = {
    '$schema': 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json',
    'name': 'fixture-plugin',
    'version': '1.0.0',
    'description': 'Local capability fixture',
    'extensions': {'ai.mistral.vibe': {
        'schemaVersion': 1,
        'toolNamespace': 'fixtureNs',
        'toolOverrides': {
            'fixture/alpha': {'name': 'alpha_direct', 'exposure': 'direct_and_programmatic'},
            'fixture/beta': {'name': 'beta_programmatic', 'exposure': 'programmatic'},
        },
    }},
}
PLUGIN_MCP = {
    '$schema': 'https://agent-plugins.org/schemas/1.0.0/mcp.schema.json',
    'mcpServers': {'fixture': {
        'type': 'stdio',
        'command': sys.executable,
        'args': ['${PLUGIN_ROOT}/mcp_server.py'],
    }},
}


def tool_results(data):
    return {m.get('tool_call_id'): m.get('content') for m in data.get('messages') or []
            if m.get('role') == 'tool' and m.get('tool_call_id')}


def search_names(content):
    if not isinstance(content, str):
        return []
    return [name for name in re.findall(r'(?m)^\d+\.\s+(\S+)', content)
            if 'fixture' in name.lower()]


def loaded_count(content):
    if not isinstance(content, str):
        return None
    match = re.search(r'(?m)^loadedFunctionCount:\s*(\d+)', content)
    return int(match.group(1)) if match else None


def bash_script(data):
    if 'call_bash' not in tool_results(data):
        return base.tool_delta('bash', {'command': 'printf capability-probe'}, 'call_bash'), 'tool_calls'
    return base.text_delta('Done.'), 'stop'


def mcp_call_delta():
    code = ("async function main() { "
            "async function call(name) { try { return await tools.mcp_fixture[name]({}); } "
            "catch (error) { return {name: error.name, message: error.message}; } } "
            "return {alpha: await call('alpha'), beta: await call('beta')}; }")
    return base.tool_delta('run_typescript', {'code': code}, 'call_mcp'), 'tool_calls'


def mcp_script(data):
    results = tool_results(data)
    if 'call_mcp' in results:
        return base.text_delta('Done.'), 'stop'
    if 'call_details' in results:
        return mcp_call_delta()
    if 'call_search' in results:
        names = search_names(results['call_search'])
        if names:
            return base.tool_delta('search_tool_functions',
                                   {'mode': 'details', 'functions': names[:10]},
                                   'call_details'), 'tool_calls'
        return mcp_call_delta()
    return base.tool_delta('search_tool_functions',
                           {'mode': 'best_match', 'query': 'fixture alpha beta'},
                           'call_search'), 'tool_calls'


def parse_json(content):
    if not isinstance(content, str):
        return content
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return None


def bash_status(content):
    if content is None:
        return 'not_called'
    doc = parse_json(content)
    if isinstance(doc, dict) and doc.get('returncode') == 0 and doc.get('stdout') == 'capability-probe':
        return 'executed'
    if isinstance(doc, dict) and 'tool_denied' in json.dumps(doc):
        return 'denied'
    return 'unknown'


def mcp_status(content):
    if content is None:
        return {}
    doc = parse_json(content)
    if not isinstance(doc, dict):
        return {'alpha': 'unknown', 'beta': 'unknown'}
    statuses = {}
    for name in ('alpha', 'beta'):
        value = doc.get(name)
        if value == f'{name}-ok':
            statuses[name] = 'executed'
        elif isinstance(value, dict) and value.get('name') == 'TypeError':
            statuses[name] = 'unavailable'
        elif isinstance(value, dict) and 'tool_denied' in json.dumps(value):
            statuses[name] = 'denied'
        else:
            statuses[name] = 'unknown'
    return statuses


def tool_names(request):
    return [tool.get('function', {}).get('name') for tool in request.get('tools') or []]


def summarize(requests):
    results = {}
    for request in requests:
        for call_id, content in tool_results(request).items():
            results.setdefault(call_id, content)
    first_tools = tool_names(requests[0])
    direct = [name for name in first_tools
              if name and ('fixture' in name.lower() or 'alpha_direct' in name
                           or 'beta_programmatic' in name)]
    details = results.get('call_details')
    return {
        'request_tools': [tool_names(request) for request in requests],
        'direct_fixture_tools': direct,
        'bash': bash_status(results.get('call_bash')),
        'search_names': search_names(results.get('call_search')),
        'details_count': loaded_count(details),
        'mcp_execution': mcp_status(results.get('call_mcp')),
        'tool_results': results,
    }


def signature(run):
    return {
        'first_tools': run['request_tools'][0],
        'direct_fixture_tools': run['direct_fixture_tools'],
        'bash': run['bash'],
        'search_names': sorted(run['search_names']),
        'details_count': run['details_count'],
        'mcp_execution': run['mcp_execution'],
    }


class Case:
    def __init__(self, root, port, *, mcp=False, plugin=False, user_mcp_name='fixture'):
        self.root = root
        self.home = root / 'vibe'
        self.repo = root / 'repo'
        self.state = root / 'state'
        self.home.mkdir(parents=True)
        self.repo.mkdir()
        self.mcp = mcp
        self.plugin = plugin
        self.user_mcp_name = user_mcp_name
        base.write_vibe_config(self.home, port)
        self.original_config = (self.home / 'config.toml').read_text()
        self.mcp_source = root / 'mcp_user.py'
        self.mcp_source.write_text(MCP_SOURCE)
        if plugin:
            plugin_root = self.home / 'plugins' / 'fixture-plugin'
            plugin_root.mkdir(parents=True)
            (plugin_root / 'plugin.json').write_text(json.dumps(PLUGIN_MANIFEST, indent=2) + '\n')
            (plugin_root / 'mcp.json').write_text(json.dumps(PLUGIN_MCP, indent=2) + '\n')
            (plugin_root / 'mcp_server.py').write_text(MCP_SOURCE)

    def write_config(self, root_settings='', server_settings=''):
        prefix = '' if root_settings.startswith('[') else root_settings
        text = 'enable_connectors = false\n' + prefix + self.original_config
        if self.mcp:
            text += ('\n[[mcp_servers]]\n'
                     f'name = "{self.user_mcp_name}"\n'
                     'transport = "stdio"\n'
                     f'command = {json.dumps(sys.executable)}\n'
                     f'args = ["{self.mcp_source}"]\n'
                     f'{server_settings}')
        if root_settings.startswith('['):
            text += root_settings
        (self.home / 'config.toml').write_text(text)

    def run(self, name, *, root_settings='', server_settings='', args=(), script, auto_approve=True):
        self.write_config(root_settings, server_settings)
        env = base.harness_env(self.home, self.state, {'TE_DISABLE': '1'})
        base.SCRIPT = script
        base.requests.clear()
        command = ['vibe', '-p', PROMPT, '--trust']
        if auto_approve:
            command.append('--auto-approve')
        out = subprocess.run([*command, *args], cwd=self.repo, env=env, text=True,
                             capture_output=True, timeout=90)
        assert out.returncode == 0, (name, out.stdout, out.stderr)
        assert base.requests, name
        result = summarize(base.requests)
        result['stderr'] = out.stderr
        print(f'{name}: bash={result["bash"]} direct={result["direct_fixture_tools"]} '
              f'search={result["search_names"]} details={result["details_count"]} '
              f'mcp={result["mcp_execution"]}', flush=True)
        return result


def sequence(case, label, script, *, baseline=None, disabled, restored=None):
    baseline = baseline or {}
    restored = baseline if restored is None else restored
    return {
        'label': label,
        'runs': {
            'baseline': case.run(f'{label} baseline', script=script, **baseline),
            'disabled': case.run(f'{label} disabled', script=script, **disabled),
            'restored': case.run(f'{label} restored', script=script, **restored),
        },
    }


def permission_settings(value):
    return {'root_settings': f'[tools.bash]\npermission = "{value}"\n', 'auto_approve': False}


def build_report(port):
    families = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        families['builtin_cli_disabled'] = sequence(
            Case(root / 'builtin-cli', port), 'builtin CLI --disabled-tools bash', bash_script,
            disabled={'args': ('--disabled-tools', 'bash')})
        families['builtin_cli_enabled'] = sequence(
            Case(root / 'builtin-cli-enabled', port), 'builtin CLI --enabled-tools read_file', bash_script,
            disabled={'args': ('--enabled-tools', 'read_file')})
        families['builtin_config_disabled'] = sequence(
            Case(root / 'builtin-config-disabled', port), 'builtin config disabled_tools bash', bash_script,
            disabled={'root_settings': 'disabled_tools = ["bash"]\n'})
        families['builtin_config_enabled'] = sequence(
            Case(root / 'builtin-config-enabled', port), 'builtin config enabled_tools read_file', bash_script,
            disabled={'root_settings': 'enabled_tools = ["read_file"]\n'})
        families['builtin_permission'] = sequence(
            Case(root / 'builtin-permission', port), 'builtin permission without auto-approve', bash_script,
            baseline=permission_settings('always'), disabled=permission_settings('never'))
        families['builtin_permission_auto'] = sequence(
            Case(root / 'builtin-permission-auto', port), 'builtin permission with auto-approve', bash_script,
            baseline={'root_settings': '[tools.bash]\npermission = "always"\n'},
            disabled={'root_settings': '[tools.bash]\npermission = "never"\n'})
        families['mcp_tool_disabled'] = sequence(
            Case(root / 'mcp-tool-disabled', port, mcp=True), 'MCP per-server disabled_tools alpha', mcp_script,
            disabled={'server_settings': 'disabled_tools = ["alpha"]\n'})
        families['mcp_server_disabled'] = sequence(
            Case(root / 'mcp-server-disabled', port, mcp=True), 'MCP server disabled', mcp_script,
            disabled={'server_settings': 'disabled = true\n'})
        families['mcp_master_off'] = sequence(
            Case(root / 'mcp-master-off', port, mcp=True), 'MCP master switch off', mcp_script,
            disabled={'root_settings': 'enable_mcp = false\n'})

        global_case = Case(root / 'mcp-global', port, mcp=True)
        global_runs = {'baseline': global_case.run('MCP global baseline', script=mcp_script)}
        for label, pattern in [('dotted', 'mcp_fixture.alpha'),
                               ('underscore', 'mcp_fixture_alpha'),
                               ('bare', 'alpha')]:
            global_runs[label] = global_case.run(
                f'MCP global {label}', root_settings=f'disabled_tools = ["{pattern}"]\n',
                script=mcp_script)
        global_runs['restored'] = global_case.run('MCP global restored', script=mcp_script)
        families['mcp_global_filters'] = {'label': 'MCP global disabled_tools spellings', 'runs': global_runs}

        families['plugin_disabled'] = sequence(
            Case(root / 'plugin-disabled', port, plugin=True), 'plugin disabled_plugins', mcp_script,
            disabled={'root_settings': 'disabled_plugins = ["fixture-plugin"]\n'})

        scope_case = Case(root / 'scope', port, mcp=True, plugin=True, user_mcp_name='userfixture')
        scope_runs = {'baseline': scope_case.run('scope baseline', script=mcp_script)}
        scope_runs['plugin_disabled'] = scope_case.run(
            'scope plugin disabled', root_settings='disabled_plugins = ["fixture-plugin"]\n',
            script=mcp_script)
        scope_runs['restored'] = scope_case.run('scope restored', script=mcp_script)
        scope_runs['master_off'] = scope_case.run(
            'scope master off', root_settings='enable_mcp = false\n', script=mcp_script)
        scope_runs['master_restored'] = scope_case.run('scope master restored', script=mcp_script)
        families['scope'] = {'label': 'user MCP and plugin scope', 'runs': scope_runs}

    version = subprocess.check_output(['vibe', '--version'], text=True).strip()
    return {
        'version': version,
        'platform': {'system': platform.platform(), 'python': platform.python_version()},
        'scenario': {
            'prompt': PROMPT,
            'model': 'fake',
            'provider': 'OpenAI-compatible scripted provider on 127.0.0.1',
            'connectors': False,
            'telemetry': False,
            'update_checks': False,
            'remote_model_calls': False,
        },
        'families': families,
    }


def verify_report(report):
    families = report['families']
    builtin = families['builtin_cli_disabled']['runs']['baseline']
    assert 'bash' in builtin['request_tools'][0], builtin
    assert builtin['bash'] == 'executed', builtin
    for name in ('mcp_tool_disabled', 'mcp_server_disabled', 'mcp_master_off', 'plugin_disabled'):
        baseline = families[name]['runs']['baseline']
        assert set(baseline['search_names']) == {'mcp_fixture.alpha', 'mcp_fixture.beta'}, (name, baseline)
        assert baseline['mcp_execution'] == {'alpha': 'executed', 'beta': 'executed'}, (name, baseline)
    for name, family in families.items():
        runs = family['runs']
        if name == 'mcp_global_filters':
            assert signature(runs['restored']) == signature(runs['baseline']), name
        elif name == 'scope':
            assert signature(runs['restored']) == signature(runs['baseline']), name
            assert signature(runs['master_restored']) == signature(runs['baseline']), name
        else:
            assert signature(runs['restored']) == signature(runs['baseline']), name


def main():
    server = HTTPServer(('127.0.0.1', 0), base.Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        report = build_report(server.server_port)
    finally:
        server.shutdown()
    verify_report(report)
    output = os.environ.get('TE_VIBE_TOOLPRUNE_OUTPUT')
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        print(f'wrote {path}')
    print(f'{report["version"]}: tool capability matrix measured; all restored runs match baseline')


if __name__ == '__main__':
    main()
