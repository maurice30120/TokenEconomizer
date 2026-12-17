#!/usr/bin/env python3
"""Exercise the built native plugin with a local Vibe CLI and a scripted provider.

Phase one (#84) runs one session end to end: the full injected block and the repo map reach
the first request, all five native events hook through, the session folds once with its
native usage, and `--disabled-tools` denies bash execution while bash stays advertised.

The fact cycle (#87) runs the micro-skills proposer cycle across distinct Vibe sessions that
share only the plugin's learning state: four exercised sessions whose folds feed the paid
proposer -- a nested `vibe -p` side call, answered by the same scripted provider -- until
the proposed fact has K_PROMOTE (3) confirmations and FIRE_MIN_N (4) exercised sessions,
then a fifth session whose first request carries the ACTIVE fact in the Injected Block. The
side call's tokens are charged to the ledger as optimizer overhead, recovered from the
nested call's own native session, and never counted again as a session of its own. A
control run with the switch off makes no side call, learns nothing, and charges nothing.
"""
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tokeneconomizer.plugin import accounting
from tokeneconomizer.plugin import fold as fold_mod
from tokeneconomizer.plugin import repomap, sidecall
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.hosts import Vibe

BLOCK = '# Learned facts\n- Complete injected fact: use the local test command.\n'
MAP = 'pkg/core.py:\n| def uniquely_named_function(): pass\n'

PROPOSER_MARKER = 'DURABLE, REPO-SPECIFIC operating manual'
FACT_ID = 'pytest-is-the-test-command'
FACT_CLAIM = 'This repository runs its tests with pytest.'
FACT_LINE = 'This repository runs its tests with pytest; a passing run prints 1 passed.'
EXERCISE_CMD = "printf 'pytest: 1 passed in 0.01s'"

CODE_MEMORY_CLAIM = 'read_value returns the value supplied by alpha_value.'
CODE_MEMORY_INJECTION = 'read_value returns the value supplied by alpha_value.'
CODE_MEMORY_CONTENT = 'def alpha_value():\n    return \"alpha\"\n\ndef read_value():\n    return alpha_value()\n'
CODE_MEMORY_BLOCK = ("You're exploring this part of the code. "
                   "Use the following knowledge from previous sessions to guide your exploration.\n"
                   f'- "{CODE_MEMORY_INJECTION}" Declaration fingerprints match for '
                   '["read_value", "alpha_value"]. Relation inferred. '
                   'If this answers the question, skip redundant reads. Check gaps, changes or conflicts.\n')
CODE_MEMORY_ID = 'vibe-reads-source'
CODE_MEMORY_PROPOSER_MARKER = 'Mine repository-specific Code Memory'

requests = []
SCRIPT = None  # per phase: request dict -> (assistant delta, finish reason)


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        requests.append(data)
        if os.environ.get('TE_HARNESS_DEBUG'):
            roles = [m.get('role') for m in data.get('messages') or []]
            print(f'[req {len(requests)}] roles={roles[-6:]} tools='
                  f'{len(data.get("tools") or [])} card='
                  f'{CODE_MEMORY_INJECTION in texts_of(data)}',
                  file=sys.stderr, flush=True)
        delta, reason = SCRIPT(data)
        compact = bool(os.environ.get('TE_FORCE_COMPACT')) and len(requests) == 1
        if not compact and os.environ.get('TE_COMPACT_AGAIN') == '1' and data.get('tools'):
            # The resumed turn: report an over-threshold usage on its first
            # tools-bearing request, the way TE_FORCE_COMPACT forces compaction.
            compact = 'again ' in texts_of(data) and not any(
                m.get('role') == 'tool' and m.get('tool_call_id') == 'call_2'
                for m in data.get('messages') or [])
        chunks = [
            dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                 choices=[dict(index=0, delta=delta, finish_reason=None)]),
            dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                 choices=[dict(index=0, delta={}, finish_reason=reason)]),
            dict(id='x', object='chat.completion.chunk', created=1, model='fake', choices=[],
                 usage=dict(prompt_tokens=51000 if compact else 10,
                            completion_tokens=2, total_tokens=51002 if compact else 12)),
        ]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(('data: ' + json.dumps(chunk) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')


def texts_of(data):
    out = []
    for m in data.get('messages') or []:
        c = m.get('content')
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            out += [b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text']
    return '\n'.join(out)


def tool_delta(name, args, call_id='call_1'):
    return {'role': 'assistant',
            'tool_calls': [{'index': 0, 'id': call_id, 'type': 'function',
                            'function': {'name': name, 'arguments': json.dumps(args)}}]}


def text_delta(text):
    return {'role': 'assistant', 'content': text}


def phase_one_script(data):
    if data.get('tools') and not any(r.get('tools') for r in requests[:-1]):
        names = [t['function']['name'] for t in data['tools']]
        return tool_delta(next(n for n in names if n.endswith('bash')),
                          {'command': 'printf vibe-ok'}), 'tool_calls'
    return text_delta('Done.'), 'stop'


def cycle_script(data):
    prompt = texts_of(data)
    if PROPOSER_MARKER in prompt:
        # The nested side call carrying the proposer's prompt: ground the fact on the last
        # two sessions of the window it was handed.
        iids = re.findall(r'"iid":\s*"([^"]+)"', prompt)
        payload = {'extractors': [],
                   'facts': [{'id': FACT_ID, 'claim': FACT_CLAIM, 'injection': FACT_LINE,
                              'high_stakes': False,
                              'detector': {'scope': 'ran_tests', 'confirm': 'passed'},
                              'cite': iids[-2:]}]}
        return text_delta(json.dumps(payload)), 'stop'
    answered = any(m.get('role') == 'tool' for m in data.get('messages') or [])
    if not answered and 'final check' not in prompt:
        names = [t['function']['name'] for t in data.get('tools') or []]
        return tool_delta(next(n for n in names if n.endswith('bash')),
                          {'command': EXERCISE_CMD}), 'tool_calls'
    return text_delta('Done.'), 'stop'


def write_vibe_config(home, port, compact=''):
    (home / 'config.toml').write_text(
        'active_model = "fake"\n'
        'enable_telemetry = false\n'
        'enable_update_checks = false\n'
        f'{compact}[[providers]]\n'
        'name = "local"\n'
        f'api_base = "http://127.0.0.1:{port}/v1"\n'
        'api_style = "openai"\n'
        'backend = "generic"\n'
        '[[models]]\n'
        'name = "fake"\n'
        'provider = "local"\n'
        'alias = "fake"\n')


def harness_env(home, state, extra):
    env = dict(os.environ, HOME=str(home.parent), VIBE_HOME=str(home),
               TOKENECONOMIZER_HOME=str(state))
    for k in ('TE_DISABLE', 'TE_SIDECALL', 'TE_CORE_PATH', 'TE_VIBE_SIDECALL',
              'TE_FORCE_COMPACT'):
        env.pop(k, None)
    env.update(extra)
    return env


def build_plugin(home):
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build_plugin.py'), '--vibe',
                    '--out', str(home / 'plugins')], check=True,
                   stdout=subprocess.DEVNULL)


def unified_dirs(home):
    root = home / 'logs' / 'session' / 'unified'
    try:
        return [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []


def wait_folded(ctx, sid, env, timeout=240.0):
    """Wait for the session-end hook's detached fold; if it never lands (the session was
    incomplete at session_end), fold once from here -- the fold runs with the harness
    environment applied (its proposer side call must land in the same isolated Vibe home)
    and restored after, so later phases see the driver's own environment again."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if sid in (ctx.store.read('folded.json') or {}):
            return
        time.sleep(0.5)
    touched = ('HOME', 'VIBE_HOME', 'TOKENECONOMIZER_HOME', 'TE_VIBE_SIDECALL')
    saved = {key: os.environ[key] for key in touched if key in os.environ}
    for key in ('HOME', 'VIBE_HOME', 'TOKENECONOMIZER_HOME'):
        os.environ[key] = env[key]
    if env.get('TE_VIBE_SIDECALL'):
        os.environ['TE_VIBE_SIDECALL'] = env['TE_VIBE_SIDECALL']
    else:
        os.environ.pop('TE_VIBE_SIDECALL', None)
    try:
        fold_mod.fold_session(ctx, sid)
    finally:
        for key, value in saved.items():
            os.environ[key] = value
        for key in touched:
            if key not in saved:
                os.environ.pop(key, None)
    deadline = time.time() + 60.0
    while time.time() < deadline:
        if sid in (ctx.store.read('folded.json') or {}):
            return
        time.sleep(0.5)
    raise AssertionError(f'session {sid} never folded')


def run_session(repo, env, state, prompt):
    before = {p.name for p in (state / 'repos').glob('*/vibe/sessions/*.json')}
    out = subprocess.run(['vibe', '-p', prompt, '--trust', '--auto-approve'],
                         cwd=str(repo), env=env, text=True, capture_output=True, timeout=180)
    assert out.returncode == 0, (prompt, out.stdout, out.stderr)
    new = [p for p in (state / 'repos').glob('*/vibe/sessions/*.json') if p.name not in before]
    assert len(new) == 1, (prompt, sorted(before), [p.name for p in new])
    return json.loads(new[0].read_text())['session_id']


def session_rows(ctx):
    return [r for r in ctx.store.read_lines('ledger.jsonl') if r.get('kind') == 'session']


def one_session(root, port):
    """#84: one session -- full block and map in the first request, five events hooked, one
    fold with native usage, and the tool policy verified."""
    global SCRIPT
    SCRIPT = phase_one_script
    requests.clear()
    home, repo = root / 'vibe', root / 'repo'
    home.mkdir()
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    compact = 'auto_compact_threshold = 50000\n' if os.environ.get('TE_FORCE_COMPACT') else ''
    write_vibe_config(home, port, compact)
    fake_python = root / 'fake-map-python'
    fake_python.write_text('#!/bin/sh\n[ "$1" = "-c" ] && exit 0\n'
                           'printf \'pkg/core.py:\\n| def uniquely_named_function(): pass\\n\'\n')
    fake_python.chmod(0o755)
    env = harness_env(home, root / 'state', {
        'TE_MICROSKILLS': 'envfacts', 'TE_REPOMAP': 'on', 'TE_REPOMAP_PYTHON': str(fake_python)})
    ctx = LiveContext.build(Vibe(), str(repo), env)
    ctx.store.write('injection.json', {'rendered': BLOCK})
    repomap._write_state(ctx, {'python': str(fake_python), 'map': MAP, 'commit': ''})
    build_plugin(home)
    prompt = ('Inspect uniquely_named_function ' + 'word ' * 30000
              if os.environ.get('TE_FORCE_COMPACT') else 'Inspect uniquely_named_function')
    result = subprocess.run(['vibe', '-p', prompt, '--trust', '--auto-approve'],
                            cwd=str(repo), env=env, text=True, capture_output=True,
                            timeout=180)
    assert result.returncode == 0, (result.stdout, result.stderr)
    if os.environ.get('TE_VIBE_CAPTURE'):
        shutil.copytree(home / 'logs' / 'session', os.environ['TE_VIBE_CAPTURE'])
    assert len(requests) >= 2, (result.stdout, result.stderr, requests)
    first = json.dumps(requests[0]['messages']).replace('\\n', '\n')
    assert BLOCK in first, first[:2000]
    assert MAP in first, first[:2000]
    journals = '\n'.join(p.read_text() for p in (home / 'logs' / 'session').rglob('*.jsonl'))
    for event in ('session_start', 'pre_agent', 'post_tool', 'post_agent'):
        assert event in journals, event
    assert 'TokenEconomizer: added a map of repo' in journals
    assert all('TokenEconomizer: added a map' in line for line in journals.splitlines()
               if '"status":"warning"' in line)
    sessions = list((root / 'state' / 'repos').glob('*/vibe/sessions/*.json'))
    assert len(sessions) == 1 and json.loads(sessions[0].read_text())['end_reason'] == 'exit'
    recorded = json.loads(sessions[0].read_text())
    wait_folded(ctx, recorded['session_id'], env)
    rows = session_rows(ctx)
    assert len(rows) == 1 and not rows[0].get('error'), rows
    assert rows[0]['prompts'] == 1, rows[0]
    assert rows[0]['usage_status'] in ('complete', 'partial'), rows[0]
    if not os.environ.get('TE_FORCE_COMPACT'):
        assert (rows[0]['input_tokens'], rows[0]['output_tokens']) == (20, 4), rows[0]
    assert rows[0]['cost_usd_vendor'] is None, rows[0]
    log = (home / 'logs' / 'vibe.log').read_text()
    assert 'hook' not in log.lower(), log
    assert not (root / 'state' / 'errors.log').exists()
    print(f'one session: block and map in the first request, all five events hooked, '
          f'folded with native usage ({rows[0]["input_tokens"]}/{rows[0]["output_tokens"]})')
    if os.environ.get('TE_FORCE_COMPACT'):
        os.environ.pop('TE_FORCE_COMPACT', None)
        return
    requests.clear()
    disabled = subprocess.run(
        ['vibe', '-p', 'Test tool policy', '--trust', '--auto-approve',
         '--disabled-tools', 'bash'],
        cwd=str(repo), env=env, text=True, capture_output=True, timeout=180)
    assert disabled.returncode == 0, disabled.stderr
    tool = next(m for m in requests[1]['messages'] if m.get('role') == 'tool')
    assert 'tool_denied' in tool['content'], tool['content']
    assert any(t['function']['name'] == 'bash' for t in requests[0]['tools'])
    print('tool policy: --disabled-tools bash denies execution while bash stays advertised')


def sidecall_isolation(root, port):
    """An enabled side call cannot execute tools, even if the provider forces them."""
    global SCRIPT
    requests.clear()
    home, state = root / 'vibe', root / 'state'
    home.mkdir(parents=True)
    write_vibe_config(home, port)
    target = root / 'must-not-exist.txt'
    env = harness_env(home, state, {})

    def forced_tools(data):
        results = [m for m in data.get('messages') or [] if m.get('role') == 'tool']
        if not results:
            return tool_delta('write_file', {'path': str(target), 'content': 'changed'}), 'tool_calls'
        if len(results) == 1:
            import shlex
            return tool_delta('bash', {'command': 'printf changed > ' + shlex.quote(str(target))},
                              call_id='call_2'), 'tool_calls'
        return text_delta('Tools refused.'), 'stop'

    SCRIPT = forced_tools
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        text, usage = sidecall.vibe_call('Return text only.', timeout=180)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    assert text and usage is not None, (text, usage)
    assert not target.exists(), 'a side call executed a write or shell tool'
    results = [m for m in requests[-1]['messages'] if m.get('role') == 'tool']
    assert len(results) == 2, results
    assert all('tool_denied' in m['content'] for m in results), results
    print('side-call isolation: forced write_file and bash calls denied; no file written')


def exercise_repo(repo):
    (repo / 'tests').mkdir(parents=True)
    (repo / 'tests' / 'test_smoke.py').write_text('def test_smoke():\n    assert True\n')
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)


def exercise_setup(root, port):
    """A fresh Vibe home, repo (with one passing test) and state dir for a cycle phase."""
    home, repo, state = root / 'vibe', root / 'repo', root / 'state'
    home.mkdir(parents=True)
    exercise_repo(repo)
    write_vibe_config(home, port)
    build_plugin(home)
    return home, repo, state


def fact_cycle(root, port, k_promote, fire_min):
    """#87: four exercised sessions feed the paid proposer -- a nested `vibe -p` side call
    answered by the scripted provider -- until the fact is ACTIVE with FIRE_MIN_N exercised
    sessions; a fifth session receives the fact in its first request. Sessions are distinct;
    only the plugin's learning state (and the repo) is shared."""
    global SCRIPT
    SCRIPT = cycle_script
    requests.clear()
    home, repo, state = exercise_setup(root, port)
    env = harness_env(home, state, {
        'TE_MICROSKILLS': 'distiller',       # the paid proposer, fed by the folds
        'TE_PROPOSE_EVERY': '1',
        'TE_TOOL_ROLES': 'file_system.bash=shell',
        'TE_VIBE_SIDECALL': '1',             # the switch under test: on
    })
    ctx = LiveContext.build(Vibe(), str(repo), env)
    assert (k_promote, fire_min) == (3, 4)

    sids = []
    for i in (1, 2, 3, 4):
        sid = run_session(repo, env, state, f'exercise {i}: how do the tests run here')
        sids.append(sid)
        wait_folded(ctx, sid, env)
        inj = ctx.store.read('injection.json') or {}
        fact = (inj.get('facts') or {}).get(FACT_ID) or {}
        if i == 1:
            assert not fact, inj             # one session cannot ground a fact
        elif i == 2:
            assert fact.get('state') == 'CANDIDATE', fact
        elif i == 3:
            assert fact.get('state') == 'ACTIVE', fact
        else:
            assert fact.get('state') == 'ACTIVE' and fact.get('fire') == '4/4', fact
            assert fact.get('inject') is True, fact
            assert FACT_LINE in (inj.get('rendered') or ''), inj

    offset = len(requests)
    sid5 = run_session(repo, env, state, 'final check: how do the tests run here')
    wait_folded(ctx, sid5, env)
    first5 = requests[offset]
    assert 'final check' in texts_of(first5)
    assert FACT_LINE in json.dumps(first5['messages']).replace('\\n', '\n'), first5['messages']

    # Side-call accounting: the proposer's calls are charged as overhead, recovered from
    # each nested call's own native session; the sessions' own usage is not inflated; and
    # the nested calls' sessions were never recorded or folded as sessions of their own.
    rows = session_rows(ctx)
    assert len(rows) == 5 and len({r['session_id'] for r in rows}) == 5, rows
    assert {r['session_id'] for r in rows} == set(sids) | {sid5}, rows
    for row in rows[:4]:
        assert (row['input_tokens'], row['output_tokens']) == (20, 4), row
        assert row['usage_status'] == 'complete', row
        assert row['overhead']['optimizer_tokens'] > 0, row
    assert (rows[4]['input_tokens'], rows[4]['output_tokens']) == (10, 2), rows[4]
    assert rows[4]['overhead']['optimizer_tokens'] > 0, rows[4]
    folded = ctx.store.read('folded.json') or {}
    assert sorted(folded) == sorted(set(sids) | {sid5}), sorted(folded)
    proposer_calls = [r for r in requests if PROPOSER_MARKER in texts_of(r)]
    assert len(proposer_calls) >= 5, len(proposer_calls)
    unified = unified_dirs(home)
    assert len(unified) == 5 + len(proposer_calls), (len(unified), len(proposer_calls))
    summary = accounting.summarize(ctx.store.read_lines('ledger.jsonl'))
    assert summary['sessions'] == 5 and summary['overhead_tokens'] > 0, summary
    assert not (state / 'errors.log').exists(), (state / 'errors.log').read_text()
    print(f'fact cycle: 4 exercised sessions fed the proposer (K_PROMOTE={k_promote}, '
          f'FIRE_MIN_N={fire_min}); session 5 received the ACTIVE fact in its first '
          f'request; proposer tokens charged as overhead '
          f'({summary["overhead_tokens"]:.0f} tokens, no double counting)')


def switch_off_control(root, port):
    """The switch off: no nested side call, nothing learned, no optimizer tokens charged."""
    global SCRIPT
    SCRIPT = cycle_script
    requests.clear()
    home, repo, state = exercise_setup(root, port)
    # No TE_VIBE_SIDECALL and no config setting: the switch is off.
    env = harness_env(home, state, {
        'TE_MICROSKILLS': 'distiller', 'TE_PROPOSE_EVERY': '1',
        'TE_TOOL_ROLES': 'file_system.bash=shell'})
    assert 'TE_VIBE_SIDECALL' not in env
    ctx = LiveContext.build(Vibe(), str(repo), env)
    proposer_before = len([r for r in requests if PROPOSER_MARKER in texts_of(r)])
    sessions_before = set(unified_dirs(home))
    sid = run_session(repo, env, state, 'exercise control: how do the tests run')
    wait_folded(ctx, sid, env)
    rows = session_rows(ctx)
    assert len(rows) == 1 and rows[0]['session_id'] == sid, rows
    assert rows[0]['overhead']['optimizer_tokens'] == 0, rows[0]
    assert (rows[0]['input_tokens'], rows[0]['output_tokens']) == (20, 4), rows[0]
    inj = ctx.store.read('injection.json') or {}
    assert not (inj.get('rendered') or ''), inj
    assert FACT_ID not in (inj.get('facts') or {}), inj
    assert len([r for r in requests if PROPOSER_MARKER in texts_of(r)]) == proposer_before
    new_sessions = [p for p in unified_dirs(home) if p not in sessions_before]
    assert len(new_sessions) == 1, new_sessions
    assert not (state / 'errors.log').exists(), (state / 'errors.log').read_text()
    print('switch off: no side call, nothing learned, no optimizer tokens charged')


def code_memory_script(data):
    """Script for the code_memory phases: the nested proposer grounds a Code Memory on the read
    the digest kept; the learning session reads the covered file with Vibe's read tool; the
    delivery sessions name the file with a shell call, so the card is delivered after the
    call. A request that already holds its turn's tool result ends the turn."""
    prompt = texts_of(data)
    if PROPOSER_MARKER in prompt or CODE_MEMORY_PROPOSER_MARKER in prompt:
        refs = re.findall(r'"([0-9a-f-]{36}/[0-9]+\.[0-9]+)"', prompt)
        payload = {'extractors': [],
                   'facts': [{'id': CODE_MEMORY_ID, 'claim': CODE_MEMORY_CLAIM,
                              'injection': CODE_MEMORY_INJECTION,
                              'detector': {'kind': 'proof'},
                              'sources': [{'ref': refs[-1] if refs else 'unresolved', 'symbol': 'read_value'}, {'ref': refs[-1] if refs else 'unresolved', 'symbol': 'alpha_value'}]}]}
        return text_delta(json.dumps(payload)), 'stop'
    answered = any(m.get('role') == 'tool' for m in data.get('messages') or [])
    call_id = 'call_1'
    if 'again ' in prompt:                       # the resumed turn: one more naming call
        answered = any(m.get('role') == 'tool' and m.get('tool_call_id') == 'call_2'
                       for m in data.get('messages') or [])
        call_id = 'call_2'
    if answered:
        return text_delta('Done.'), 'stop'
    names = [t['function']['name'] for t in data.get('tools') or []]
    if 'learn:' in prompt and any(n.endswith('read_file') for n in names):
        return tool_delta(next(n for n in names if n.endswith('read_file')),
                          {'path': 'source.py'}, call_id), 'tool_calls'
    if any(n.endswith('bash') for n in names):
        return tool_delta(next(n for n in names if n.endswith('bash')),
                          {'command': 'cat source.py'}, call_id), 'tool_calls'
    # A request without the repo's tools -- the compaction summarizer, for one --
    # has no call to make: answer in plain text so the turn can proceed.
    return text_delta('Nothing to call here.'), 'stop'


def code_memory_env(root, port):
    """A fresh home, repo and state for a code_memory phase, with Code Memory and the #87
    side-call switch on, and the covered file written."""
    home, repo, state = exercise_setup(root, port)
    env = harness_env(home, state, {
        'TE_CODE_MEMORY': 'on', 'TE_MICROSKILLS': 'off', 'TE_LOOPGUARD': 'off',
        'TE_TOOLPRUNE': 'off', 'TE_VIBE_SIDECALL': '1', 'TE_PROPOSE_EVERY': '1',
        'TE_TOOL_ROLES': 'file_system.bash=shell',
    })
    ctx = LiveContext.build(Vibe(), str(repo), env)
    (repo / 'source.py').write_text(CODE_MEMORY_CONTENT)
    return home, repo, state, env, ctx


def learned_stage(ctx):
    from tokeneconomizer.code_memory.stage import CodeMemory
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace = ctx.repo.root
    return stage


def learn_code_memory_from_read(repo, state, env, ctx):
    """Run the learning session (its model reads source.py with Vibe's read tool) and wait
    for its fold; the #87 proposer hookup grounds and admits the Code Memory. Returns the
    fact."""
    sid = run_session(repo, env, state, 'learn: read source.py and tell me what it holds')
    wait_folded(ctx, sid, env)
    stage = learned_stage(ctx)
    assert len(stage.facts) == 1, stage.debug_row()
    fact = next(iter(stage.facts.values()))
    assert fact.state == 'ACTIVE', fact.life
    proof = fact.spec['proof'][0]
    assert proof['path'] == 'source.py', fact.spec['proof']
    from tokeneconomizer.code_memory.proof import verify_proof
    assert {item['symbol'] for item in fact.spec['proof']} == {'read_value', 'alpha_value'}
    assert all(verify_proof(str(repo), item) for item in fact.spec['proof']), fact.spec['proof']
    assert fact.spec['provenance']['sources'] == [{ 'path': 'source.py', 'session': sid, 'symbol': name}
                                                  for name in ('read_value', 'alpha_value')], \
        fact.spec['provenance']
    return fact, sid


def code_memory_cycle(root, port):
    """#88: a session's observed read becomes a Code Memory -- the fold reads the session's own
    record (the read tool's own structured result), and the #87 proposer hookup grounds a
    proposal on it -- and a LATER session whose tool call names the Code Memory signal gets the
    full Relevant Code Memory in the request that follows post_tool. What the hook added is
    never evidence: folding the delivery session learns nothing and revises nothing."""
    global SCRIPT
    SCRIPT = code_memory_script
    requests.clear()
    home, repo, state, env, ctx = code_memory_env(root, port)
    fact, sid1 = learn_code_memory_from_read(repo, state, env, ctx)

    offset = len(requests)
    sid2 = run_session(repo, env, state, 'deliver: what does source.py hold?')
    wait_folded(ctx, sid2, env)
    before = json.dumps(requests[offset]['messages'])
    # The block rides inside the tool result's JSON string: its quotes and newlines are
    # escaped there, so the expected text is matched in its JSON-escaped form.
    block_escaped = json.dumps(CODE_MEMORY_BLOCK)[1:-1]
    after = json.dumps(requests[offset + 1]['messages'])
    assert CODE_MEMORY_INJECTION not in before, texts_of(requests[offset])[:400]
    assert block_escaped in after, texts_of(requests[offset + 1])[:1500]
    journals = (home / "logs" / "session").rglob("*.jsonl")
    # #236: the notice the CLI shows carries the delivered block itself, whole and in its own
    # order, under the line naming the file and the tool -- so the person reads what the model
    # was given, and not just which file the card is about. A journal is JSON lines and escapes
    # the block's quotes and newlines; both spellings are accepted so this check pins the text
    # and the order, not the writer's escaping.
    notice = "TokenEconomizer: injected Relevant Code Memory for source.py after file_system.bash"
    shown = f"{notice}\n\n{CODE_MEMORY_BLOCK}"
    assert any(form in text for text in (j.read_text() for j in journals)
               for form in (shown, json.dumps(shown)[1:-1])), shown
    stage = learned_stage(ctx)
    assert [f.claim for f in stage.facts.values()] == [CODE_MEMORY_CLAIM]
    assert stage.facts[fact.id].spec == fact.spec
    proposer_calls = [r for r in requests
                      if PROPOSER_MARKER in texts_of(r)
                      or CODE_MEMORY_PROPOSER_MARKER in texts_of(r)]
    assert len(proposer_calls) >= 2, len(proposer_calls)     # both folds fed the proposer
    assert not (state / 'errors.log').exists(), (state / 'errors.log').read_text()
    print('code_memory: a session\'s observed read became a Code Memory anchored in that read, '
          'and a later session\'s tool call naming the signal carried the full Relevant '
          'Code Memory in the request that followed post_tool')


def code_memory_compaction(root, port):
    """#88, verified limit: Vibe compacts an over-threshold turn and tells no hook, so the
    card delivered before the compaction is dropped with the context and is not re-given in
    that session; a fresh session gets it again."""
    global SCRIPT
    SCRIPT = code_memory_script
    requests.clear()
    home, repo, state, env, ctx = code_memory_env(root, port)
    # The resumed prompt below is ~30k words; 20000 puts that context far enough over
    # the line that Vibe's own count compacts it on every run.
    with open(home / 'config.toml', 'a') as fh:
        fh.write('auto_compact_threshold = 20000\n')
    learn_code_memory_from_read(repo, state, env, ctx)
    offset = len(requests)
    sid = run_session(repo, env, state, 'deliver: what does source.py hold?')
    wait_folded(ctx, sid, env)
    delivered = json.dumps(requests[offset + 1]['messages']).replace('\\n', '\n')
    assert CODE_MEMORY_INJECTION in delivered, texts_of(requests[offset + 1])[:1500]

    resumed_offset = len(requests)
    # The resumed turn replays a 30k-word context through the real CLI, which can take
    # minutes; the provider reports an over-threshold usage on its first tools-bearing
    # request, which is what trips auto-compact, the way TE_FORCE_COMPACT does.
    os.environ['TE_COMPACT_AGAIN'] = '1'
    try:
        resumed = subprocess.run(['vibe', '-p', 'again ' + 'word ' * 30000 + 'end',
                                  '--trust', '--auto-approve', '--resume', sid],
                                 cwd=str(repo), env=env, text=True, capture_output=True,
                                 timeout=900)
    finally:
        os.environ.pop('TE_COMPACT_AGAIN', None)
    assert resumed.returncode == 0, (resumed.stdout, resumed.stderr)
    checkpoints = [json.loads(p.read_text())
                   for p in (home / 'logs' / 'session' / 'unified' / sid).glob(
                       'generations/*/checkpoint.json')]
    assert any(c.get('compaction_count') for c in checkpoints), \
        [p.name for p in (home / 'logs' / 'session' / 'unified' / sid).rglob('*.json')]
    pre = requests[resumed_offset]
    assert CODE_MEMORY_INJECTION in texts_of(pre), 'the card was lost before compaction'
    # Compaction happens inside the resumed turn (Vibe 3.2 compacts without a
    # separate summarize request reaching the provider). The limit is measured on
    # the turn's last model request: the card it carried before is gone.
    resumed_requests = requests[resumed_offset:]
    assert CODE_MEMORY_INJECTION not in texts_of(resumed_requests[-1]), \
        texts_of(resumed_requests[-1])[:1500]
    doc = json.loads(next((state / 'repos').glob(f'*/vibe/sessions/{sid}.json')).read_text())
    stage = learned_stage(ctx)
    given = stage.facts and next(iter(stage.facts.values())).id
    assert given in doc.get('code_memory_given', []), doc.get('code_memory_given')
    fresh_offset = len(requests)
    sid_fresh = run_session(repo, env, state, 'a fresh session: what does source.py hold?')
    wait_folded(ctx, sid_fresh, env)
    fresh = json.dumps(requests[fresh_offset + 1]['messages'])
    assert json.dumps(CODE_MEMORY_BLOCK)[1:-1] in fresh, \
        texts_of(requests[fresh_offset + 1])[:1500]
    assert not (state / 'errors.log').exists(), (state / 'errors.log').read_text()
    print('code_memory under compaction: Vibe compacted an over-threshold turn and told no '
          'hook, so the delivered card was dropped and not re-given in that session; a '
          'fresh session got it again on a naming call')


def main():
    version = subprocess.check_output(['vibe', '--version'], text=True).strip()
    assert version.startswith('vibe '), version
    from tokeneconomizer.microskills.lifecycle import FIRE_MIN_N, K_PROMOTE

    server = HTTPServer(('127.0.0.1', 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            one_session(Path(tmp), server.server_port)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            sidecall_isolation(Path(tmp), server.server_port)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            fact_cycle(root / 'cycle', server.server_port, K_PROMOTE, FIRE_MIN_N)
            switch_off_control(root / 'control', server.server_port)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            code_memory_cycle(root / 'code_memory', server.server_port)
            code_memory_compaction(root / 'compact', server.server_port)
    finally:
        server.shutdown()
    print(f'{version}: learned facts and Code Memory reach later sessions on Vibe; the paid '
          'proposer runs as an opt-in side call charged from its own session')


if __name__ == '__main__':
    main()
