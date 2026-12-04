#!/usr/bin/env python3
"""Exercise the built native package with Vibe 3.2 and a local scripted provider."""
import contextlib
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tokeneconomizer.knowledge.digest import session_unit
from tokeneconomizer.knowledge.observation import reads
from tokeneconomizer.knowledge.stage import KNOWLEDGE_HEADER, Knowledge, workspace_id
from tokeneconomizer.plugin import fold, repomap, sidecall
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.hosts import Vibe

BLOCK = '# Learned facts\n- Complete injected fact: use the local test command.\n'
MAP = 'pkg/core.py:\n| def uniquely_named_function(): pass\n'
# The `vibe` the harness runs, from PATH. 3.2.0 and 3.2.1 were both measured to behave the same
# on the points this harness relies on -- the tools a request advertises, what the filter
# denies under `--auto-approve`, and the Keychain read the dummy key suppresses -- so both
# are accepted below.
VIBE = 'vibe'
VERSIONS = ('vibe 3.2.0', 'vibe 3.2.1')
# What tells a proposer's own nested `vibe -p` from a session of the harness: each proposer
# prompt opens with its own words, and the shared one carries both.
PROPOSER_MARKS = ('Mine repository-specific Knowledge', 'REPO-SPECIFIC operating manual')
# A native Fact, as the proposer writes one, and a Knowledge: both are lines of injected text,
# so neither carries a quote or a newline the JSON around them would have to escape.
FACT_LINE = 'Run the tests here with `python -m pytest -q`; it passes.'
KNOWLEDGE_LINE = 'source.txt holds the two values the harness observed.'
requests = []
# What the scripted provider answers: `side` is the nested proposer call, `turn` is a session's
# own turns -- a tool call on its first one, then its reply.
side = {'answer': lambda prompt: '', 'usage': True}
turn = {'tool': None, 'text': 'Done.'}


def prompt_of(data):
    """The text a request's user messages carry, which is how a proposer call is told apart."""
    return '\n'.join(str(m.get('content') or '') for m in data.get('messages') or []
                     if m.get('role') == 'user')


def is_proposer(data):
    return any(mark in prompt_of(data) for mark in PROPOSER_MARKS)


def model_text(data):
    """Everything a request gave the model, as text: the messages in order, their strings and
    text blocks, and the arguments of a tool call it carried."""
    out = []
    for m in data.get('messages') or []:
        content = m.get('content')
        if isinstance(content, str):
            out.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and isinstance(block.get('text'), str):
                    out.append(block['text'])
        for call in m.get('tool_calls') or []:
            out.append(str((call.get('function') or {}).get('arguments') or ''))
    return '\n'.join(out)


def fact_declaration(prompt):
    """The Native Fact the proposer proposes, cited on every session the digest shows: the
    detector's scope and confirm both hold on the command each session ran."""
    cites = re.findall(r'"iid": "([^"]+)"', prompt)
    return json.dumps({'extractors': [], 'facts': [{
        'id': 'pytest-here', 'claim': 'The tests run with python -m pytest -q and pass.',
        'injection': FACT_LINE, 'high_stakes': False,
        'detector': {'scope': 'pytest', 'confirm': 'passed'}, 'cite': cites}]})


def knowledge_declaration(prompt):
    """The Knowledge the proposer proposes on the first ref the digest shows: the read itself is
    the evidence, and the engine proves it."""
    ref = re.search(r'"refs":\s*\[\s*"([^"]+)"', prompt)
    if ref is None:
        return json.dumps({'extractors': [], 'facts': []})
    return json.dumps({'extractors': [], 'facts': [{
        'id': 'observed-source', 'claim': 'source.txt is the file the harness reads.',
        'injection': KNOWLEDGE_LINE, 'sources': [{'ref': ref.group(1)}],
        'detector': {'kind': 'proof'}}]})


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        requests.append(data)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        prompt_tokens, total = 10, 12
        if os.environ.get('TE_FORCE_COMPACT') and len(requests) == 1:
            prompt_tokens, total = 51000, 51002
        usage = dict(prompt_tokens=prompt_tokens, completion_tokens=2, total_tokens=total)
        if is_proposer(data):
            if not side['usage']:
                usage = None
            delta = {'role': 'assistant', 'content': side['answer'](prompt_of(data))}
            reason = 'stop'
        elif turn['tool'] and not any(m.get('role') == 'tool' for m in data['messages']):
            name, args = turn['tool']
            delta = {'role': 'assistant', 'tool_calls': [{'index': 0, 'id': 'call_1', 'type': 'function',
                     'function': {'name': name, 'arguments': json.dumps(args)}}]}
            reason = 'tool_calls'
        else:
            delta = {'role': 'assistant', 'content': turn['text']}
            reason = 'stop'
        chunks = [dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                       choices=[dict(index=0, delta=delta, finish_reason=None)]),
                  dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                       choices=[dict(index=0, delta={}, finish_reason=reason)])]
        if usage:
            chunks.append(dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                               choices=[], usage=usage))
        for chunk in chunks:
            self.wfile.write(('data: ' + json.dumps(chunk) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')


def vibe_run(env, repo, prompt, *flags):
    """One `vibe -p` session against the scripted provider, which may never reach the Keychain."""
    result = subprocess.run([VIBE, '-p', prompt, *(flags or ('--trust', '--auto-approve'))],
                            cwd=repo, env=env, text=True, capture_output=True, timeout=180)
    assert 'Keychain' not in (result.stdout or '') + (result.stderr or ''), result.stderr
    assert result.returncode == 0, (result.stdout, result.stderr)
    return result


def recorded_sessions(ctx):
    """The sessions the plugin recorded in this store, by id."""
    return {p.stem for p in Path(ctx.store.path('sessions')).glob('*.json')}


def new_session(ctx, before):
    """The one session the plugin recorded since `before`."""
    found = recorded_sessions(ctx) - before
    assert len(found) == 1, found
    return found.pop()


@contextlib.contextmanager
def exported(env):
    """`env` as this process's environment while a fold runs here. A hook folds in a process
    whose environment is exactly this, and the fold's side call inherits it -- `VIBE_HOME` and
    `HOME` included, or the nested `vibe -p` would read the person's own `~/.vibe`, and
    `TE_VIBE_SIDECALL`, which is what decides whether that call happens at all."""
    saved = dict(os.environ)
    for key in list(os.environ):
        del os.environ[key]
    os.environ.update(env)
    try:
        yield
    finally:
        for key in list(os.environ):
            del os.environ[key]
        os.environ.update(saved)


def fold_recorded(ctx, session_id, env, timeout=180):
    """The session's ledger row, folding it here as the CLI does: a session end only hands its
    fold to a detached `te fold`, so the harness runs that fold itself and then reads the row --
    whichever of the two folds wins, the row is written once, at the end of the work."""
    with exported(env):
        fold.fold_session(ctx, session_id)
    deadline = time.time() + timeout
    while True:
        row = next((r for r in ctx.store.read_lines('ledger.jsonl')
                    if r.get('session_id') == session_id), None)
        if row or time.time() >= deadline:
            return row
        time.sleep(.2)


def injection(ctx):
    """The Injected Block the last fold rendered (`injection.json`)."""
    return json.loads(Path(ctx.store.path('injection.json')).read_text())


def records_for(transcript):
    """The Claude-shaped entries a Vibe session converts to, as the fold reads them."""
    from tokeneconomizer.trace.vibe import converted_entries
    return converted_entries(transcript)


def fact_reuse(root, env, version):
    """#87: a Fact the proposer learns through a nested `vibe -p` reaches a later session's
    Injected Block, and no side call happens while the switch is off.

    A Native Fact enters the Injected Block only once it is ACTIVE on three confirmations and has
    been exercised on four sessions (`microskills.lifecycle.K_PROMOTE`, `FIRE_MIN_N`), so the
    sessions that make it eligible are folded first; the session that reuses it is the one whose
    first request is checked."""
    repo = root / 'facts-repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    on = dict(env, TOKENECONOMIZER_HOME=str(root / 'facts-state'), TE_MICROSKILLS='on',
              TE_MICROSKILLS_PROPOSE_EVERY='1', TE_KNOWLEDGE='off', TE_VIBE_SIDECALL='1',
              TE_REPOMAP='off', TE_TOOLPRUNE='off', TE_LOOPGUARD='off')
    ctx = LiveContext.build(Vibe(), str(repo), on)
    turn.update(tool=('bash', {'command': "printf 'pytest: 1 passed\\n'"}), text='Done.')
    side.update(answer=fact_declaration, usage=True)
    requests.clear()
    for n in range(4):
        before = recorded_sessions(ctx)
        vibe_run(on, repo, f'Run the test command, pass {n}')
        sid = new_session(ctx, before)
        row = fold_recorded(ctx, sid, on)
        assert row and not row.get('error'), row
        if n == 0:
            # One session is not enough: the Fact needs two cites to be admitted, and it enters
            # the block only once it has been exercised on four sessions.
            assert injection(ctx)['rendered'] == '', injection(ctx)
    # Every fold ran the proposer, and each of those calls was a nested `vibe -p` against this
    # provider: the plugin's only Vibe runner is `sidecall.vibe_call`.
    proposers = [r for r in requests if is_proposer(r)]
    assert len(proposers) == 4, len(proposers)
    assert FACT_LINE not in model_text(requests[0]), model_text(requests[0])
    # Eligibility: four sessions exercised it and confirmed it, so it is in the block.
    block = injection(ctx)['rendered']
    assert '# repo operating manual' in block, block
    assert FACT_LINE in block, block
    # The next session is a distinct one, sharing only this repository's state.
    requests.clear()
    before = recorded_sessions(ctx)
    vibe_run(on, repo, 'Which command runs the tests here?')
    first = model_text(requests[0])
    assert FACT_LINE in first, first
    assert BLOCK not in first, first
    fold_recorded(ctx, new_session(ctx, before), on)     # its own fold, so none is left pending
    print(f'{version}: #87 a Fact the nested `vibe -p` proposer wrote reached the next '
          "session's first model request (4 sessions cleared the firing gate).")

    # The switch: with `TE_VIBE_SIDECALL` unset the same fold runs no side call, learns nothing,
    # and is charged nothing.
    repo_off = root / 'facts-off-repo'
    repo_off.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo_off)], check=True)
    off = dict(on, TOKENECONOMIZER_HOME=str(root / 'facts-off-state'))
    off.pop('TE_VIBE_SIDECALL', None)
    ctx_off = LiveContext.build(Vibe(), str(repo_off), off)
    requests.clear()
    before = recorded_sessions(ctx_off)
    vibe_run(off, repo_off, 'Run the test command, off')
    row = fold_recorded(ctx_off, new_session(ctx_off, before), off)
    assert row and not row.get('error'), row
    # A proposer call names its repository, so one this repository's fold made is the one to
    # find -- never a nested call a still-pending fold of another repository left running.
    assert not [r for r in requests
                if is_proposer(r) and ctx_off.repo.label in prompt_of(r)], len(requests)
    assert row['overhead']['optimizer_tokens'] == 0, row['overhead']
    assert injection(ctx_off)['rendered'] == '', injection(ctx_off)
    print(f'{version}: #87 with TE_VIBE_SIDECALL unset the fold made no side call, learned '
          'nothing and charged no optimizer tokens.')


def knowledge_after_tool(root, env, version):
    """#88: a genuine read through Vibe's own tool becomes Knowledge whose evidence is that read,
    and a later session's tool call naming it is given the full Relevant Knowledge after the
    result. What the hooks inject never becomes evidence itself."""
    repo = root / 'knowledge-repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    source = repo / 'source.txt'
    source.write_text('observed line one\nobserved line two\n')
    on = dict(env, TOKENECONOMIZER_HOME=str(root / 'knowledge-state'), TE_KNOWLEDGE='on',
              TE_MICROSKILLS='off', TE_MICROSKILLS_PROPOSE_EVERY='1', TE_VIBE_SIDECALL='1',
              TE_REPOMAP='off', TE_TOOLPRUNE='off', TE_LOOPGUARD='off')
    ctx = LiveContext.build(Vibe(), str(repo), on)
    assert ctx.config.knowledge and ctx.config.microskills == 'off'
    side.update(answer=knowledge_declaration, usage=True)
    turn.update(tool=('read_file', {'path': str(source)}), text='Done.')
    requests.clear()
    before = recorded_sessions(ctx)
    vibe_run(on, repo, 'Read source.txt')
    sid = new_session(ctx, before)
    row = fold_recorded(ctx, sid, on)
    assert row and not row.get('error'), row
    # The proposer read the session's own read, and admission proved it against the file.
    proposers = [r for r in requests if is_proposer(r)]
    assert len(proposers) == 1, len(proposers)
    assert f'{sid}/0.0' in prompt_of(proposers[0]), prompt_of(proposers[0])
    stage = Knowledge.load(workspace_id(ctx.repo.label, ctx.repo.root), ctx.mech_dir)
    stage.workspace = ctx.repo.root
    fact, = stage.facts.values()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert fact.spec['proof'] == [{'path': 'source.txt', 'sha256': digest}], fact.spec['proof']
    assert fact.spec['provenance']['sources'] == [{'path': 'source.txt', 'session': sid}]
    assert stage.contract_valid(fact)
    # The next session names the signal in a tool call: the card follows that result.
    requests.clear()
    before = recorded_sessions(ctx)
    vibe_run(on, repo, 'Read source.txt again')
    sid2 = new_session(ctx, before)
    fold_recorded(ctx, sid2, on)
    turns = [r for r in requests if not is_proposer(r)]
    assert len(turns) == 2, len(turns)
    assert KNOWLEDGE_HEADER not in model_text(turns[0]), model_text(turns[0])
    delivered = model_text(turns[1])
    assert KNOWLEDGE_HEADER in delivered and KNOWLEDGE_LINE in delivered, delivered
    assert f'- "{KNOWLEDGE_LINE}"' in delivered, delivered
    session = ctx.store.read(f'sessions/{sid2}.json')
    assert session['knowledge_given'] == [fact.id], session.get('knowledge_given')
    # Vibe shows its client the hook's `system_message`, so the person is told what was
    # delivered and against which tool, not left to discover it in the model's context.
    journals = '\n'.join(p.read_text() for p in
                          (Path(env['VIBE_HOME']) / 'logs' / 'session').rglob('*.jsonl'))
    notice = 'TokenEconomizer: injected Relevant Knowledge for source.txt after '
    assert notice in journals, journals[-2000:]
    print(f'{version}: #88 the read through file_system.read_file was proved as the Knowledge '
          'evidence, and the next session got the full Relevant Knowledge after its tool call.')

    # The injected card lands in the tool's own message, after the result Vibe reported, so that
    # message no longer describes a read: the fold takes no unit from it, and what a hook wrote
    # can never be the code a Knowledge stands on. The read it is about is still proved where it
    # was made, in the session that made it.
    transcript = session['transcript']
    converted = records_for(transcript)
    result = next(b for e in converted for b in (e['message']['content']
                  if isinstance(e['message']['content'], list) else [])
                  if b.get('type') == 'tool_result')
    assert KNOWLEDGE_HEADER in result['content'], result['content']
    assert reads(converted, str(repo), host='vibe') == []
    unit = session_unit(transcript, str(repo), sid2, host='vibe')
    assert [s['message'] for s in unit['sequences']] == ['Read source.txt again'], unit['sequences']
    assert unit['units'] == [] and KNOWLEDGE_HEADER not in json.dumps(unit), unit
    (_position, read), = reads(records_for(ctx.store.read(f'sessions/{sid}.json')['transcript']),
                               str(repo), host='vibe')
    assert read['path'] == 'source.txt' and read['record']['proof']['sha256'] == digest
    assert read['record']['content'] == source.read_text()
    print(f'{version}: #88 the card sits in the tool message after the result and proves nothing: '
          'the fold took the one genuine read of source.txt and no Knowledge from hook text.')

    # Separate accounting: the nested call's tokens are its own row, the session keeps its own
    # measurement, and an unpriced side call is charged an estimate rather than nothing.
    # Its two requests hold 10 in / 2 out each, and the session's own usage is only that:
    # 20 + 4 * 5 (output) = 40 effective tokens. The nested call's export holds 10 in / 2 out of
    # its own: 10 + 2 * 5 = 20, charged apart, so neither number counts the other call.
    assert row['requests'] == 2, row
    assert (row['input_tokens'], row['output_tokens']) == (20, 4), row
    assert row['effective_tokens'] == 40, row
    assert row['knowledge']['optimizer_tokens'] == 20, row['knowledge']
    assert row['overhead']['optimizer_tokens'] == row['knowledge']['optimizer_tokens'], row
    assert sidecall.vibe_usage({}) is None and sidecall.vibe_usage({'usage': {}}) is None
    assert sidecall.vibe_usage({'usage': {'input_tokens': 0, 'output_tokens': 0,
                                         'cached_input_tokens': 0}}) is None
    side.update(answer=lambda prompt: json.dumps({'extractors': [], 'facts': []}), usage=False)
    requests.clear()
    before = recorded_sessions(ctx)
    vibe_run(on, repo, 'Read source.txt a third time')
    unpriced = fold_recorded(ctx, new_session(ctx, before), on)
    assert unpriced['knowledge']['optimizer_tokens'] > 0, unpriced['knowledge']
    assert unpriced['overhead']['optimizer_tokens'] == unpriced['knowledge']['optimizer_tokens']
    assert unpriced['requests'] == 2, unpriced
    print(f'{version}: side-call tokens were charged apart from the session usage (20 optimizer '
          'tokens, 20/4 session tokens, 40 effective), and an export without usage was charged '
          'an estimate, never zero.')


def main():
    version = subprocess.check_output([VIBE, '--version'], text=True).strip()
    assert version in VERSIONS, version
    server = HTTPServer(('127.0.0.1', 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp); home = root / 'vibe'; home.mkdir(); repo = root / 'repo'; repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            (home / 'config.toml').write_text(f'''active_model = "fake"
enable_telemetry = false
enable_update_checks = false
{'auto_compact_threshold = 50000' if os.environ.get('TE_FORCE_COMPACT') else ''}
[[providers]]
name = "local"
api_base = "http://127.0.0.1:{server.server_port}/v1"
api_style = "openai"
backend = "generic"
[[models]]
name = "fake"
provider = "local"
alias = "fake"
''')
            fake_python = root / 'fake-map-python'
            fake_python.write_text('#!/bin/sh\n[ "$1" = "-c" ] && exit 0\nprintf \'pkg/core.py:\\n| def uniquely_named_function(): pass\\n\'\n')
            fake_python.chmod(0o755)
            env = dict(os.environ, HOME=str(root), VIBE_HOME=str(home), TOKENECONOMIZER_HOME=str(root / 'state'),
                       TE_MICROSKILLS='envfacts', TE_LOOPGUARD='off', TE_REPOMAP='on',
                       TE_REPOMAP_PYTHON=str(fake_python), TE_TOOLPRUNE='off',
                       # Vibe reads a provider key from the macOS Keychain unless the key's own
                       # variable holds a value: the dummy is what keeps this harness offline.
                       MISTRAL_API_KEY='dummy')
            for k in ('TE_DISABLE', 'TE_SIDECALL', 'TE_CORE_PATH', 'TE_VIBE_SIDECALL', 'TE_KNOWLEDGE'):
                env.pop(k, None)
            ctx = LiveContext.build(Vibe(), str(repo), env)
            ctx.store.write('injection.json', {'rendered': BLOCK})
            repomap._write_state(ctx, {'python': str(fake_python), 'map': MAP, 'commit': ''})
            subprocess.run([sys.executable, str(ROOT / 'scripts/build_plugin.py'), '--vibe',
                            '--out', str(home / 'plugins')], check=True)
            turn.update(tool=('bash', {'command': 'printf vibe-ok'}), text='Done.')
            result = vibe_run(env, repo, ('Inspect uniquely_named_function ' + ('word ' * 30000) if os.environ.get('TE_FORCE_COMPACT') else 'Inspect uniquely_named_function'))
            if os.environ.get('TE_VIBE_CAPTURE'):
                shutil.copytree(home / 'logs/session', os.environ['TE_VIBE_CAPTURE'])
            assert len(requests) >= 2, (result.stdout, result.stderr, requests)
            first = model_text(requests[0])
            assert BLOCK in first, first
            assert MAP in first, [(str(p), p.read_text()) for p in (root / 'state').rglob('*.json') if p.stat().st_size < 5000]
            journals = '\n'.join(p.read_text() for p in (home / 'logs/session').rglob('*.jsonl'))
            for event in ('session_start', 'pre_agent', 'post_tool', 'post_agent'):
                assert event in journals, event
            assert 'TokenEconomizer: added a map of repo' in journals
            assert all('TokenEconomizer: added a map' in line for line in journals.splitlines()
                       if '"status":"warning"' in line)
            sessions = list((root / 'state/repos').glob('*/vibe/sessions/*.json'))
            assert len(sessions) == 1 and json.loads(sessions[0].read_text()).get('end_reason') == 'exit'
            recorded = json.loads(sessions[0].read_text())
            folded = fold.fold_session(ctx, recorded['session_id'])
            if folded is None:
                rows = ctx.store.read_lines('ledger.jsonl')
                folded = next((r for r in rows if r.get('session_id') == recorded['session_id']), None)
            assert folded and not folded.get('error'), (folded, ctx.store.read('folded.json'))
            assert folded['prompts'] == 1, folded
            if os.environ.get('TE_FORCE_COMPACT'):
                native = Path(folded['session_id'])
                native = home / 'logs/session/unified' / native
                current = json.loads((native / 'CURRENT').read_text())
                checkpoint = json.loads((native / 'generations' / current['generation'] / 'checkpoint.json').read_text())
                assert checkpoint['compaction_count'] > 0, checkpoint
                normalized = Vibe().mechanism_trace(str(native), str(root))
                lines = [json.loads(line) for line in Path(normalized).read_text().splitlines()]
                call = next(b for r in lines for b in (r['message']['content'] if isinstance(r['message']['content'], list) else []) if b.get('type') == 'tool_use')
                response = next(b for r in lines for b in (r['message']['content'] if isinstance(r['message']['content'], list) else []) if b.get('type') == 'tool_result')
                assert call['id'] == response['tool_use_id'] == 'call_1'
                assert call['name'] == 'file_system.bash' and 'vibe-ok' in response['content']
            assert folded['usage_status'] in ('complete', 'partial'), folded
            if not os.environ.get('TE_FORCE_COMPACT'):
                assert (folded['input_tokens'], folded['output_tokens']) == (20, 4), folded
            assert folded['cost_usd_vendor'] is None, folded
            log = (home / 'logs/vibe.log').read_text()
            assert 'hook' not in log.lower(), log
            assert not (root / 'state/errors.log').exists()
            requests.clear()
            os.environ.pop('TE_FORCE_COMPACT', None)
            vibe_run(env, repo, 'Test tool policy', '--trust', '--auto-approve',
                     '--disabled-tools', 'bash')
            tool_result = next(m for m in requests[1]['messages'] if m.get('role') == 'tool')
            assert 'tool_denied' in tool_result['content'], tool_result
            assert any(t['function']['name'] == 'bash' for t in requests[0]['tools'])
            print(f'{version}: --disabled-tools bash denies execution while still advertising bash.')
            print(f'{version}: all five hooks ran, and the complete block and turn map reached the local provider.')
            fact_reuse(root, env, version)
            knowledge_after_tool(root, env, version)
            # Nothing Vibe wrote mentions the Keychain: every run above set the dummy key, and a
            # fallback to the real one leaves its mark in a log. The installed bundles are this
            # repository's own files (its README names the Keychain), not Vibe's output.
            written = [p for p in (home / 'logs').rglob('*')
                       if p.is_file() and '/plugins/' not in p.as_posix()]
            for path in [home / 'config.toml', *written]:
                assert 'Keychain' not in path.read_text(errors='replace'), path
            print(f'{version}: MISTRAL_API_KEY=dummy held for every run -- the sessions and their '
                  'nested proposer calls -- and no output or log mentions the Keychain.')
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
