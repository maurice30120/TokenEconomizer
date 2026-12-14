import json

from te_bench.arms import ARMS
from te_bench.facade import Economizer


def test_code_memory_fold_tracks_edited_files_in_fresh_and_resumed_series(tmp_path):
    cell = tmp_path / 'cell'
    expected = []
    for fresh, filename in ((True, 'First.tsx'), (False, 'Second.tsx')):
        run_dir = tmp_path / filename
        run_dir.mkdir()
        events = [
            {'type': 'assistant', 'message': {'content': [{
                'type': 'tool_use', 'id': 'write', 'name': 'Write',
                'input': {'file_path': f'src/{filename}'},
            }]}},
            {'type': 'user', 'message': {'content': [{
                'type': 'tool_result', 'tool_use_id': 'write', 'content': 'written',
            }]}},
        ]
        (run_dir / 'transcript.jsonl').write_text(
            chr(10).join(json.dumps(event) for event in events), encoding='utf-8')
        econ = Economizer(ARMS['code-memory-only'].cfg(), agent='claude', repo='example/react',
                          results_root=str(cell), fresh=fresh)
        task = {'instance_id': filename}
        econ.run_kwargs(task)
        econ.after_task(task, {}, str(run_dir), {'resolved': True})

        state_path, = (cell / 'code_memory_state').glob('*.json')
        state = json.loads(state_path.read_text(encoding='utf-8'))
        expected.append([filename])
        assert [row['edited_files'] for row in state['window']] == expected