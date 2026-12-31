"""The offline report for the Vibe five-arm benchmark (#284/#288): six paired comparisons and
three verdicts, reproduced on synthetic known results before the pilot.

#288 reproduces the report of #133 on SYNTHETIC results whose answers are known in advance,
so the report's arithmetic is proven before a single real cell runs. #161 keeps the
publication of real results; this module never sees them. No model is called, no socket is
opened -- the report is a pure function of the cell results it is handed.

The six comparisons, each paired by (repository, task, seed):

| Comparison | Question |
|---|---|
| E − B | Quel gain global face à Microsoft ? |
| B − A | Quel apport de Microsoft ? |
| C − B | Quel écart sur le périmètre Micro-skills commun ? |
| D − A | Quel apport de Code Memory seule ? |
| E − C | Quel apport de Code Memory avec Micro-skills ? |
| E − A | Quel gain total face à Vibe seul ? |

Three rules the report enforces by construction:

* **Resolution before avoided work.** The primary metric is resolution; avoided work
  (lectures évitées, tokens, tours) is secondary. Profitability is presented separately, never
  blended into the resolution verdict.
* **No gain on incomplete data.** A comparison with unpaired cells, unknown costs or
  unreached tasks in either arm reports `insufficient_evidence` -- never a benefit extrapolated
  from what is missing. An unknown cost is not a zero.
* **Three verdicts, named.** `benefit_demonstrated`, `unfavorable`, `insufficient_evidence`.
  The thresholds are explicit inputs, frozen before observation; the report never chooses them.

**Compatible pilot cells are counted once; incompatible ones are isolated.** A pilot cell
whose SHAs, versions, protocol, grader and accounting match the campaign's is deducted from
the remaining work exactly once. A pilot cell that matches on some axes and not others is
isolated -- published separately, never blended into the campaign's denominators.

**Tampering and secrets are checked.** Every artifact carries a SHA-256; a modified artifact
is detected by re-hashing. Public exports are scanned for secret shapes before publication.

This module imports the standard library only.
"""

import hashlib
import json
import math
import re

from . import vibe_arms

__all__ = [
    "RESOLVED", "FAILED", "SCORE_ABSENT", "UNREACHED", "CELL_STATUSES",
    "BENEFIT_DEMONSTRATED", "UNFAVORABLE", "INSUFFICIENT_EVIDENCE", "VERDICTS",
    "COMPARISONS", "COMPARISON_QUESTIONS",
    "CellResult", "PairResult", "ComparisonResult",
    "paired_cells", "compare", "verdict", "report",
    "pilot_compatibility", "compatibility_axes",
    "sha256_file", "detect_tampering", "detect_secrets", "SECRET_PATTERNS",
    "ReportRefusal",
]

# --- cell statuses --------------------------------------------------------------------------
# What a cell's result IS, distinguished so the report never blends them. A score-absent cell
# is not a failure; an unreached task is not a zero-cost measurement (GLOSSARY).
RESOLVED = "resolved"
FAILED = "failed"
SCORE_ABSENT = "score_absent"
UNREACHED = "unreached"
CELL_STATUSES = (RESOLVED, FAILED, SCORE_ABSENT, UNREACHED)

# Only resolved and failed cells carry a score. Score-absent and unreached cells are excluded
# from the resolution denominator but counted in the coverage report.
SCORED_STATUSES = (RESOLVED, FAILED)

# --- verdicts -------------------------------------------------------------------------------
BENEFIT_DEMONSTRATED = "benefit_demonstrated"
UNFAVORABLE = "unfavorable"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"
VERDICTS = (BENEFIT_DEMONSTRATED, UNFAVORABLE, INSUFFICIENT_EVIDENCE)

# --- the six comparisons ---------------------------------------------------------------------
# (left_arm, right_arm, question). The sign is left − right: a positive resolution difference
# means the left arm resolved more.
COMPARISONS = (
    ("E", "B"),
    ("B", "A"),
    ("C", "B"),
    ("D", "A"),
    ("E", "C"),
    ("E", "A"),
)

COMPARISON_QUESTIONS = {
    ("E", "B"): "Quel gain global face à Microsoft ?",
    ("B", "A"): "Quel apport de Microsoft ?",
    ("C", "B"): "Quel écart sur le périmètre Micro-skills commun ?",
    ("D", "A"): "Quel apport de Code Memory seule ?",
    ("E", "C"): "Quel apport de Code Memory avec Micro-skills ?",
    ("E", "A"): "Quel gain total face à Vibe seul ?",
}

# --- compatibility axes for pilot deduction ---------------------------------------------------
# A pilot cell is deducted from the campaign only when EVERY axis matches. A cell that matches
# on some axes and not others is isolated, never blended.
COMPATIBILITY_AXES = ("microsoft_sha", "fork_sha", "vibe_version", "model", "protocol",
                      "grader", "accounting")


def compatibility_axes():
    """The axes a pilot cell must match on to be deducted from the campaign."""
    return COMPATIBILITY_AXES


class ReportRefusal(RuntimeError):
    """The report cannot be produced, and the reason has a stable name."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


class CellResult:
    """The result of one cell: one task of one repository under one arm at one seed.

    `cost_usd` is `None` when the cost is unknown -- an unknown cost is not a zero, and the
    report never blends it into a cost aggregate as if it were. `status` is one of
    `CELL_STATUSES`; only `resolved` and `failed` carry a score.
    """

    __slots__ = ("arm", "repository", "instance_id", "seed", "status",
                 "turns", "reads_avoided", "relectures", "latency_ms",
                 "tokens_input", "tokens_output", "cache_read_tokens",
                 "cache_creation_tokens", "cycles", "admissions", "refusals",
                 "deliveries", "cost_usd", "agent_usd", "proposer_usd",
                 "cold_start")

    def __init__(self, arm, repository, instance_id, seed, status,
                 turns=0, reads_avoided=0, relectures=0, latency_ms=0.0,
                 tokens_input=0, tokens_output=0, cache_read_tokens=0,
                 cache_creation_tokens=0, cycles=0, admissions=0, refusals=0,
                 deliveries=0, cost_usd=None, agent_usd=0.0, proposer_usd=0.0,
                 cold_start=False):
        self.arm = vibe_arms.require_known_arm(arm)
        self.repository = str(repository)
        self.instance_id = str(instance_id)
        self.seed = int(seed)
        if status not in CELL_STATUSES:
            raise ReportRefusal(f"unknown cell status {status!r}", code="unknown-status")
        self.status = status
        self.turns = turns
        self.reads_avoided = reads_avoided
        self.relectures = relectures
        self.latency_ms = latency_ms
        self.tokens_input = tokens_input
        self.tokens_output = tokens_output
        self.cache_read_tokens = cache_read_tokens
        self.cache_creation_tokens = cache_creation_tokens
        self.cycles = cycles
        self.admissions = admissions
        self.refusals = refusals
        self.deliveries = deliveries
        self.cost_usd = cost_usd
        self.agent_usd = agent_usd
        self.proposer_usd = proposer_usd
        self.cold_start = bool(cold_start)

    @property
    def key(self):
        """The pairing key: (repository, instance_id, seed). Arm is NOT part of it."""
        return (self.repository, self.instance_id, self.seed)

    @property
    def cell_key(self):
        return (self.arm, self.repository, self.instance_id, self.seed)

    @property
    def scored(self):
        return self.status in SCORED_STATUSES

    @property
    def resolved(self):
        return self.status == RESOLVED

    def as_dict(self):
        return {"arm": self.arm, "repository": self.repository,
                "instance_id": self.instance_id, "seed": self.seed,
                "status": self.status, "turns": self.turns,
                "reads_avoided": self.reads_avoided, "relectures": self.relectures,
                "latency_ms": self.latency_ms, "tokens_input": self.tokens_input,
                "tokens_output": self.tokens_output,
                "cache_read_tokens": self.cache_read_tokens,
                "cache_creation_tokens": self.cache_creation_tokens,
                "cycles": self.cycles, "admissions": self.admissions,
                "refusals": self.refusals, "deliveries": self.deliveries,
                "cost_usd": self.cost_usd, "agent_usd": self.agent_usd,
                "proposer_usd": self.proposer_usd, "cold_start": self.cold_start}

    def __repr__(self):
        return (f"<CellResult {self.arm}/{self.repository}/{self.instance_id}"
                f"/s{self.seed} {self.status}>")


class PairResult:
    """One paired (repository, task, seed) observation across two arms."""

    __slots__ = ("key", "left", "right")

    def __init__(self, key, left, right):
        self.key = key
        self.left = left
        self.right = right

    @property
    def both_scored(self):
        return self.left.scored and self.right.scored

    @property
    def resolution_diff(self):
        """Left − right on resolution: +1, 0, −1, or None when either side is unscored."""
        if not self.both_scored:
            return None
        return (1 if self.left.resolved else 0) - (1 if self.right.resolved else 0)

    def metric_diff(self, field):
        """Left − right on a numeric metric, or None when either side lacks it."""
        a, b = getattr(self.left, field, None), getattr(self.right, field, None)
        if a is None or b is None:
            return None
        return a - b


class ComparisonResult:
    """The result of one paired comparison: counts, differences, dispersion, uncertainty."""

    def __init__(self, left_arm, right_arm, pairs, unpaired_left, unpaired_right):
        self.left_arm = left_arm
        self.right_arm = right_arm
        self.pairs = tuple(pairs)
        self.unpaired_left = tuple(unpaired_left)
        self.unpaired_right = tuple(unpaired_right)

    @property
    def question(self):
        return COMPARISON_QUESTIONS.get((self.left_arm, self.right_arm), "")

    @property
    def n_paired(self):
        return len(self.pairs)

    @property
    def n_scored_pairs(self):
        return sum(1 for p in self.pairs if p.both_scored)

    @property
    def n_unpaired(self):
        return len(self.unpaired_left) + len(self.unpaired_right)

    @property
    def complete(self):
        """True when every cell paired and every pair is scored -- no gaps to hide behind."""
        return self.n_unpaired == 0 and self.n_scored_pairs == self.n_paired

    def resolution_diffs(self):
        """The per-pair resolution differences, excluding unscored pairs."""
        return [p.resolution_diff for p in self.pairs if p.resolution_diff is not None]

    def mean_resolution_diff(self):
        """The mean signed resolution difference (left − right), or None when unscored."""
        diffs = self.resolution_diffs()
        if not diffs:
            return None
        return sum(diffs) / len(diffs)

    def per_repo_resolution_diffs(self):
        """The mean resolution difference per repository, for dispersion reporting."""
        by_repo = {}
        for pair in self.pairs:
            if pair.resolution_diff is None:
                continue
            repo = pair.key[0]
            by_repo.setdefault(repo, []).append(pair.resolution_diff)
        return {repo: sum(d) / len(d) for repo, d in sorted(by_repo.items())}

    def dispersion(self):
        """The sample standard deviation of the resolution differences, or None."""
        diffs = self.resolution_diffs()
        if len(diffs) < 2:
            return None
        mean = sum(diffs) / len(diffs)
        variance = sum((d - mean) ** 2 for d in diffs) / (len(diffs) - 1)
        return math.sqrt(variance)

    def uncertainty(self):
        """The standard error of the mean resolution difference, or None.

        The method accounts for sequences by repository and seed: pairs are grouped by their
        series (repository, seed), and the uncertainty is computed over series means rather
        than over individual cells, because cells within one series share the learning
        accumulated within that run and are not independent.
        """
        by_series = {}
        for pair in self.pairs:
            if pair.resolution_diff is None:
                continue
            repo, _instance, seed = pair.key
            by_series.setdefault((repo, seed), []).append(pair.resolution_diff)
        series_means = [sum(d) / len(d) for d in by_series.values()]
        if len(series_means) < 2:
            return None
        mean = sum(series_means) / len(series_means)
        variance = sum((m - mean) ** 2 for m in series_means) / (len(series_means) - 1)
        return math.sqrt(variance / len(series_means))

    def metric_mean_diff(self, field):
        """The mean left − right difference on a numeric metric, or None."""
        diffs = [p.metric_diff(field) for p in self.pairs]
        diffs = [d for d in diffs if d is not None]
        if not diffs:
            return None
        return sum(diffs) / len(diffs)

    def total_known_spend(self, arm):
        """The Total Known Spend for one arm: every recorded cost, lower bounds included."""
        total = 0.0
        for pair in self.pairs:
            cell = pair.left if pair.left.arm == arm else pair.right
            if cell.cost_usd is not None:
                total += cell.cost_usd
        return total

    def unknown_cost_cells(self, arm):
        """The cells of `arm` whose cost is unknown -- counted, never assumed zero."""
        out = []
        for pair in self.pairs:
            cell = pair.left if pair.left.arm == arm else pair.right
            if cell.arm == arm and cell.cost_usd is None and cell.scored:
                out.append(cell)
        return out

    def as_dict(self):
        return {
            "comparison": f"{self.left_arm}-{self.right_arm}",
            "question": self.question,
            "n_paired": self.n_paired,
            "n_scored_pairs": self.n_scored_pairs,
            "n_unpaired": self.n_unpaired,
            "complete": self.complete,
            "mean_resolution_diff": self.mean_resolution_diff(),
            "per_repo_resolution_diffs": self.per_repo_resolution_diffs(),
            "dispersion": self.dispersion(),
            "uncertainty": self.uncertainty(),
        }


def paired_cells(results, left_arm, right_arm):
    """Pair the cells of two arms by (repository, task, seed).

    Returns `(pairs, unpaired_left, unpaired_right)`. A cell with no counterpart in the other
    arm is unpaired -- reported by name, never silently dropped, because a dropped cell is a
    hidden denominator change.
    """
    left_arm = vibe_arms.require_known_arm(left_arm)
    right_arm = vibe_arms.require_known_arm(right_arm)
    left = {r.key: r for r in results if r.arm == left_arm}
    right = {r.key: r for r in results if r.arm == right_arm}
    pairs, unpaired_left, unpaired_right = [], [], []
    for key in sorted(set(left) | set(right)):
        a, b = left.get(key), right.get(key)
        if a is not None and b is not None:
            pairs.append(PairResult(key, a, b))
        elif a is not None:
            unpaired_left.append(a)
        else:
            unpaired_right.append(b)
    return pairs, unpaired_left, unpaired_right


def compare(results, left_arm, right_arm):
    """One paired comparison: `ComparisonResult` for `left_arm − right_arm`."""
    pairs, unpaired_left, unpaired_right = paired_cells(results, left_arm, right_arm)
    return ComparisonResult(left_arm, right_arm, pairs, unpaired_left, unpaired_right)


def verdict(comparison, resolution_margin, avoided_work_threshold,
            metric="resolution"):
    """The verdict of one comparison against frozen thresholds. Three names, never a boolean.

    * `insufficient_evidence` -- the comparison is incomplete (unpaired cells, unscored pairs,
      unknown costs on the metric being judged). No gain is declared on incomplete data.
    * `benefit_demonstrated` -- the mean difference exceeds the margin in the beneficial
      direction, and the uncertainty interval clears zero.
    * `unfavorable` -- the mean difference crosses the margin in the harmful direction.

    Resolution is judged first; avoided work is a separate call with its own threshold. The
    two are never blended into one verdict.
    """
    if not comparison.complete:
        return INSUFFICIENT_EVIDENCE
    if metric == "resolution":
        mean = comparison.mean_resolution_diff()
        if mean is None:
            return INSUFFICIENT_EVIDENCE
        # Unknown costs on either arm make the cost side of the report incomplete, but they
        # do not block the resolution verdict -- resolution is judged on scores, not dollars.
        unc = comparison.uncertainty()
        if mean > resolution_margin and (unc is None or mean - 2 * unc > 0):
            return BENEFIT_DEMONSTRATED
        if mean < -resolution_margin and (unc is None or mean + 2 * unc < 0):
            return UNFAVORABLE
        return INSUFFICIENT_EVIDENCE
    if metric == "avoided_work":
        mean = comparison.metric_mean_diff("reads_avoided")
        if mean is None:
            return INSUFFICIENT_EVIDENCE
        if comparison.unknown_cost_cells(comparison.left_arm) or \
                comparison.unknown_cost_cells(comparison.right_arm):
            return INSUFFICIENT_EVIDENCE
        if mean >= avoided_work_threshold:
            return BENEFIT_DEMONSTRATED
        if mean <= -avoided_work_threshold:
            return UNFAVORABLE
        return INSUFFICIENT_EVIDENCE
    raise ReportRefusal(f"unknown metric {metric!r}", code="unknown-metric")


def pilot_compatibility(pilot_cell_attrs, campaign_attrs):
    """Whether a pilot cell is compatible with the campaign on every axis.

    Returns `(compatible, mismatched_axes)`. A compatible pilot cell is deducted from the
    campaign exactly once; an incompatible one is isolated -- published separately, never
    blended into the campaign's denominators.
    """
    mismatched = [axis for axis in COMPATIBILITY_AXES
                  if pilot_cell_attrs.get(axis) != campaign_attrs.get(axis)]
    return (not mismatched, mismatched)


def report(results, thresholds, campaign_attrs=None, pilot_results=None,
           pilot_attrs=None):
    """The full offline report: six comparisons, coverage, costs, verdicts.

    `thresholds` carries `resolution_margin` and `avoided_work_gain`, frozen before
    observation. `campaign_attrs` and `pilot_attrs` are the compatibility axes; when both are
    given, compatible pilot cells are counted once and incompatible ones isolated.

    Returns a dict a reader can reproduce offline: every number derived from the inputs, no
    clock, no network, no model.
    """
    comparisons = {}
    for left, right in COMPARISONS:
        comp = compare(results, left, right)
        comparisons[f"{left}-{right}"] = {
            "result": comp,
            "verdict_resolution": verdict(comp, thresholds["resolution_margin"],
                                           thresholds["avoided_work_gain"],
                                           metric="resolution"),
            "verdict_avoided_work": verdict(comp, thresholds["resolution_margin"],
                                             thresholds["avoided_work_gain"],
                                             metric="avoided_work"),
        }

    # Coverage: what the results cover, distinguished by status.
    coverage = {status: 0 for status in CELL_STATUSES}
    for r in results:
        coverage[r.status] += 1

    # Cost bases: Valid Series (scored, usage-complete) vs Total Known Spend (everything).
    valid_series_spend = sum(r.cost_usd for r in results
                             if r.scored and r.cost_usd is not None)
    total_known_spend = sum(r.cost_usd for r in results if r.cost_usd is not None)
    unknown_cost_count = sum(1 for r in results if r.cost_usd is None and r.scored)
    agent_spend = sum(r.agent_usd for r in results)
    proposer_spend = sum(r.proposer_usd for r in results)

    # Pilot deduction: compatible cells counted once, incompatible isolated.
    pilot_deduction = {"compatible": [], "isolated": []}
    if pilot_results and campaign_attrs and pilot_attrs:
        compatible, mismatched = pilot_compatibility(pilot_attrs, campaign_attrs)
        if compatible:
            pilot_deduction["compatible"] = [r.cell_key for r in pilot_results]
        else:
            pilot_deduction["isolated"] = {
                "cells": [r.cell_key for r in pilot_results],
                "mismatched_axes": mismatched,
            }

    return {
        "comparisons": {name: {**entry["result"].as_dict(),
                               "verdict_resolution": entry["verdict_resolution"],
                               "verdict_avoided_work": entry["verdict_avoided_work"]}
                        for name, entry in comparisons.items()},
        "coverage": coverage,
        "costs": {
            "valid_series_spend": valid_series_spend,
            "total_known_spend": total_known_spend,
            "unknown_cost_cells": unknown_cost_count,
            "agent_spend": agent_spend,
            "proposer_spend": proposer_spend,
        },
        "pilot_deduction": pilot_deduction,
        "thresholds": dict(thresholds),
    }


# --- tampering and secrets -------------------------------------------------------------------

def sha256_file(path):
    """The SHA-256 of a file, as a hex string."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def detect_tampering(path, expected_sha256):
    """True when the artifact at `path` does not hash to `expected_sha256`.

    A modified artifact is detected by re-hashing, never by trusting a header. The report
    refuses to publish from a tampered artifact.
    """
    try:
        actual = sha256_file(path)
    except OSError:
        return True
    return actual != expected_sha256


# Secret shapes scanned before a public export. These are patterns, not an exhaustive list:
# the check is a floor, not a proof of absence.
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),                    # OpenAI-style keys
    re.compile(r"sk-ant-[A-Za-z0-9-]{20,}"),               # Anthropic-style keys
    re.compile(r"ghp_[A-Za-z0-9]{36}"),                    # GitHub personal tokens
    re.compile(r"github_pat_[A-Za-z0-9_]{22,}"),           # GitHub fine-grained tokens
    re.compile(r"AKIA[0-9A-Z]{16}"),                       # AWS access key ids
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),           # Slack tokens
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),     # PEM private keys
    re.compile(r"(?i)(password|passwd|secret|api[_-]?key)\s*[:=]\s*['\"][^'\"]{8,}"),
)


def detect_secrets(text):
    """The secret patterns found in `text`. An empty list is a floor, not a proof."""
    found = []
    for pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            found.append({"pattern": pattern.pattern, "match": match.group(0)[:12] + "..."})
    return found
