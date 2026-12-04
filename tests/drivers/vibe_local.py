#!/usr/bin/env python3
"""Exercise the built native package with Vibe 3.2.0 and a local scripted provider."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.hosts import Vibe
from tokeneconomizer.plugin import repomap

BLOCK = '# Learned facts\n- Complete injected fact: use the local test command.\n'
MAP = 'pkg/core.py:\n| def uniquely_named_function(): pass\n'
requests = []


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        requests.append(data)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        if data.get('tools') and not any(r.get('tools') for r in requests[:-1]):
            names = [t['function']['name'] for t in data['tools']]
            tool = next(n for n in names if n.endswith('bash'))
            delta = {'role': 'assistant', 'tool_calls': [{'index': 0, 'id': 'call_1', 'type': 'function',
                     'function': {'name': tool, 'arguments': '{"command":"printf vibe-ok"}'}}]}
            reason = 'tool_calls'
        else:
            delta = {'role': 'assistant', 'content': 'Done.'}
            reason = 'stop'
        chunks = [dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                       choices=[dict(index=0, delta=delta, finish_reason=None)]),
                  dict(id='x', object='chat.completion.chunk', created=1, model='fake',
                       choices=[dict(index=0, delta={}, finish_reason=reason)]),
                  dict(id='x', object='chat.completion.chunk', created=1, model='fake', choices=[],
                       usage=dict(prompt_tokens=(51000 if os.environ.get('TE_FORCE_COMPACT') and len(requests) == 1 else 10), completion_tokens=2, total_tokens=(51002 if os.environ.get('TE_FORCE_COMPACT') and len(requests) == 1 else 12)))]
        for chunk in chunks:
            self.wfile.write(('data: ' + json.dumps(chunk) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')


def main():
    version = subprocess.check_output(['vibe', '--version'], text=True).strip()
    assert version == 'vibe 3.2.0', version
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
                       TE_REPOMAP_PYTHON=str(fake_python), TE_TOOLPRUNE='off')
            for k in ('TE_DISABLE', 'TE_SIDECALL', 'TE_CORE_PATH'):
                env.pop(k, None)
            ctx = LiveContext.build(Vibe(), str(repo), env)
            ctx.store.write('injection.json', {'rendered': BLOCK})
            repomap._write_state(ctx, {'python': str(fake_python), 'map': MAP, 'commit': ''})
            subprocess.run([sys.executable, str(ROOT / 'scripts/build_plugin.py'), '--vibe',
                            '--out', str(home / 'plugins')], check=True)
            result = subprocess.run(['vibe', '-p', ('Inspect uniquely_named_function ' + ('word ' * 30000) if os.environ.get('TE_FORCE_COMPACT') else 'Inspect uniquely_named_function'), '--trust',
                                     '--auto-approve'], cwd=repo, env=env, text=True,
                                    capture_output=True, timeout=60)
            if os.environ.get('TE_VIBE_CAPTURE'):
                shutil.copytree(home / 'logs/session', os.environ['TE_VIBE_CAPTURE'])
            assert result.returncode == 0, result.stderr
            assert len(requests) >= 2, (result.stdout, result.stderr, requests)
            first = json.dumps(requests[0]['messages'])
            assert BLOCK in first.replace('\\n', '\n'), first
            assert MAP in first.replace('\\n', '\n'), [(str(p), p.read_text()) for p in (root / 'state').rglob('*.json') if p.stat().st_size < 5000]
            journals = '\n'.join(p.read_text() for p in (home / 'logs/session').rglob('*.jsonl'))
            for event in ('session_start', 'pre_agent', 'post_tool', 'post_agent'):
                assert event in journals, event
            assert 'TokenEconomizer: added a map of repo' in journals
            assert all('TokenEconomizer: added a map' in line for line in journals.splitlines()
                       if '"status":"warning"' in line)
            sessions = list((root / 'state/repos').glob('*/vibe/sessions/*.json'))
            assert len(sessions) == 1 and json.loads(sessions[0].read_text()).get('end_reason') == 'exit'
            from tokeneconomizer.plugin import fold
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
            disabled = subprocess.run(['vibe', '-p', 'Test tool policy', '--trust', '--auto-approve',
                                       '--disabled-tools', 'bash'], cwd=repo, env=env, text=True,
                                      capture_output=True, timeout=60)
            assert disabled.returncode == 0, disabled.stderr
            tool_result = next(m for m in requests[1]['messages'] if m.get('role') == 'tool')
            assert 'tool_denied' in tool_result['content'], tool_result
            assert any(t['function']['name'] == 'bash' for t in requests[0]['tools'])
            print('Vibe 3.2.0: --disabled-tools bash denies execution while still advertising bash.')
            print('Vibe 3.2.0: all five hooks ran, and the complete block and turn map reached the local provider.')
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
