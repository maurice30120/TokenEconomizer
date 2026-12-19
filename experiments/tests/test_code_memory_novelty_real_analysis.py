"""Synthetic unit tests for scoring only; these are not model evidence."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_real_analysis as A
import code_memory_novelty_real_scenarios as R


def test_candidate_scoring_separates_relation_value_sources_and_admission():
    expectation = R.expectation('pure_reread', 2)
    fact = {'id': 'cm1', 'claim': 'read_value calls alpha_value and returns A-17',
            'injection': 'read_value calls alpha_value and returns A-17',
            'sources': [{'ref': 's/0.0', 'symbol': 'read_value'},
                        {'ref': 's/0.0', 'symbol': 'alpha_value'}]}
    keys = {'a.py::read_value', 'a.py::alpha_value'}

    scored = A.score_candidate(fact, expectation, keys, keys)

    assert scored['direction_correct'] is True
    assert scored['exact_value'] is True
    assert scored['sources_complete'] is True
    assert scored['admitted_complete'] is True
    assert scored['correct_answer'] is True


def test_comment_only_context_is_not_silently_treated_as_code_proof():
    expectation = R.expectation('new_comment', 5)
    fact = {'id': 'cm1', 'claim': 'read_value calls alpha_value and returns A-17',
            'injection': 'read_value calls alpha_value and returns A-17', 'sources': []}

    scored = A.score_candidate(fact, expectation, set(), set())

    assert scored['direction_correct'] is True
    assert scored['context_correct'] is False
    assert scored['correct_answer'] is False
    assert scored['context_source'] == 'comment-only-not-code-proof'


def test_qualified_collision_uses_path_and_symbol_not_body_alone():
    expectation = R.expectation('qualified_collision', 5)
    fact = {'id': 'b-read', 'claim': 'In b.py, read returns source_value, which returns B-42',
            'injection': 'read calls source_value; source_value returns B-42', 'sources': []}

    scored = A.score_candidate(fact, expectation,
                               {'b.py::read', 'b.py::source_value'},
                               {'b.py::read', 'b.py::source_value'})

    assert scored['direction_correct'] is True
    assert scored['exact_value'] is True
    assert scored['sources_complete'] is True
    assert A.score_candidate(fact, expectation, {'a.py::read', 'a.py::source_value'}, set()
                             )['sources_complete'] is False


def test_native_fallback_is_cm_not_asked_not_an_incorrect_cm_answer():
    arm = {'calls': [{'call_index': 0, 'fold': 5, 'kind': 'native'}],
           'public': {'ticks': [{'fold': 5, 'cited': [], 'admitted': [], 'rejected': [],
                                 'citation_unresolved': []}]}}
    record = {'call_index': 0, 'status': 'answered', 'kind': 'native',
              'raw_response': json.dumps({'extractors': [], 'facts': [
                  {'id': 'native', 'claim': 'pytest runs tests', 'cite': ['s1']}]})}

    scored = A.score_tick('pure_reread', arm, record)

    assert scored['assessment'] == 'cm-not-asked-native-fallback'
    assert scored['correct_answer'] is None
    assert scored['native_candidates'] == 1


def test_unknown_usage_and_cost_stay_unknown_and_prior_context_is_visible():
    records = [
        {'call_index': 0, 'status': 'answered', 'prompt_chars': 100,
         'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12},
         'cost_usd': 0.0, 'session_id': 's1', 'earlier_session_ids': [],
         'parent_session_id': None, 'prior_context_present': False, 'resume_used': False,
         'conversation_context_tokens': 80},
        {'call_index': 1, 'status': 'answered', 'prompt_chars': 200, 'usage': None,
         'cost_usd': None, 'session_id': 's2', 'earlier_session_ids': ['s1'],
         'parent_session_id': None, 'prior_context_present': True, 'resume_used': False,
         'conversation_context_tokens': None},
    ]

    usage = A.usage_summary(records)
    context = A.context_summary(records)

    assert usage['total_tokens'] is None
    assert usage['missing_usage_calls'] == [1]
    assert usage['cost_usd'] is None
    assert usage['prompt_chars'] == 300
    assert context['status'] == 'prior-context-present'
    assert context['prior_context_calls'] == [1]
    assert context['conversation_context_tokens'] is None


def test_missing_call_is_not_converted_to_an_empty_answer():
    arm = {'calls': [{'call_index': 0, 'fold': 2, 'kind': 'shared'}],
           'public': {'ticks': [{'fold': 2, 'cited': [], 'admitted': [], 'rejected': [],
                                 'citation_unresolved': []}]}}

    scored = A.score_tick('pure_reread', arm, None)

    assert scored['assessment'] == 'missing-call-record'
    assert scored['correct_answer'] is None
    assert scored['raw_response_used'] is False


def _comparison_arm(ticks, stock_correct=True):
    return {
        'ticks': ticks,
        'final_stock': {'correct_answer': stock_correct, 'correct_relation': stock_correct,
                        'exact_value': stock_correct, 'context_correct': None,
                        'source_completeness': stock_correct,
                        'admission_complete': stock_correct},
        'usage': {'total_tokens': 100, 'cost_usd': 0.0},
        'context': {'retention_audit_complete': True},
    }


def _quality_tick(fold, kind, value):
    return {'fold': fold, 'kind': kind, 'correct_answer': value,
            'correct_relation': value, 'exact_value': value, 'context_correct': None,
            'source_completeness': value, 'admission_complete': value}


def test_native_omission_is_redundant_when_final_stock_retains_the_answer():
    witness = _comparison_arm([_quality_tick(fold, 'shared', True) for fold in R.TICKS])
    novelty = _comparison_arm([
        _quality_tick(2, 'shared', True), _quality_tick(5, 'native', None),
        _quality_tick(8, 'native', None),
    ], stock_correct=True)

    compared = A.compare_scenario('pure_reread', witness, novelty)

    assert compared['losses'] == []
    assert sorted({row['fold'] for row in compared['redundant_omissions']}) == [5, 8]
    assert all(row['mechanism'] == 'no-cm-call-retained-in-stock'
               for row in compared['redundant_omissions'])


def test_native_omission_is_useful_loss_when_stock_does_not_retain_the_answer():
    witness = _comparison_arm([_quality_tick(fold, 'shared', True) for fold in R.TICKS])
    novelty = _comparison_arm([
        _quality_tick(2, 'shared', True), _quality_tick(5, 'native', None),
        _quality_tick(8, 'native', None),
    ], stock_correct=False)

    compared = A.compare_scenario('pure_reread', witness, novelty)

    assert compared['redundant_omissions'] == []
    assert {row['component'] for row in compared['losses']} >= {'correct_answer', 'source_completeness'}
    assert all(row['mechanism'] == 'no-cm-call' for row in compared['losses'])
    assert all(row['novelty']['correct_answer'] is None for row in compared['cycles'][1:])


def test_shared_regression_is_separate_from_cumulative_information_loss():
    witness = _comparison_arm([_quality_tick(fold, 'shared', True) for fold in R.TICKS])
    novelty = _comparison_arm([
        _quality_tick(2, 'shared', True), _quality_tick(5, 'shared', False),
        _quality_tick(8, 'shared', True),
    ], stock_correct=True)

    compared = A.compare_scenario('pure_reread', witness, novelty)

    assert compared['losses'] == []
    assert sorted({row['fold'] for row in compared['response_regressions']}) == [5]
    assert compared['cycles'][1]['correctness_parity'] is False
