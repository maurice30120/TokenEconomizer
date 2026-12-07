"""A sliced run must never be handed the project Web-Bench keeps as its reference.

Web-Bench reads `startTask` twice: as one end of a range, and as the switch that says "this
run starts from the solved `src`, it is a calibration" (`settings/bench.ts`, "if startTask
exists, it indicates a calibration process, copy from src"). A run of the first N tasks needs
only the range, so it must leave `startTask` out -- with it, every task's request arrives
carrying the finished application, and the grade measures an edit instead of the task.
"""
from te_harness.webbench import task_range_cfg

FULL = ['init', 'task-1', 'task-2', 'task-3', 'task-4', 'task-5']


def test_a_prefix_range_slices_with_end_task_alone():
    assert task_range_cfg(['init', 'task-1', 'task-2'], FULL) == {'endTask': 'task-2'}


def test_a_prefix_range_of_a_project_without_an_init_task_carries_no_start_task():
    """The react, nextjs, zustand shape: the first task IS the stream's first task."""
    assert task_range_cfg(['task-1', 'task-2'], FULL[1:]) == {'endTask': 'task-2'}


def test_no_start_task_is_what_keeps_the_seed_off_the_reference_src():
    """The key IS the switch: absent, the evaluator copies `src-init` and not `src`."""
    assert 'startTask' not in task_range_cfg(['task-1', 'task-2', 'task-3'], FULL[1:])


def test_a_mid_stream_range_keeps_both_bounds():
    assert task_range_cfg(['task-2', 'task-3'], FULL) == {'startTask': 'task-2',
                                                          'endTask': 'task-3'}


def test_a_whole_stream_or_an_unknown_one_carries_neither_bound():
    assert task_range_cfg(FULL, FULL) == {}
    assert task_range_cfg([], FULL) == {}
    assert task_range_cfg(['task-1'], []) == {}
