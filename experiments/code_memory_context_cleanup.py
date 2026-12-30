"""PROTOTYPE: net-gain-guarded, fixed-cadence native proposer rendering.

The real fold, cadence, prompt construction, shared proposer and admission are unchanged.
`ContextCleanupDistiller` obtains the real native context with `super()` and replaces only its
Task digests JSON span. Code Memory context is never transformed.

In a contiguous run of exactly equivalent native evidence, the first public digest stays intact
and every later occurrence keeps its own chronological object and `iid`, with `same_as` naming
the first full entry directly. Equivalence excludes only `iid`; it includes every other
public/private digest field and aligned raw (command, output) pairs. Raw pairs must reproduce
the private blobs exactly.

A short English note explains that same_as is the same observation from a distinct session and
that the current entry's own iid must be cited. It is added only to a compacted candidate. Its
character and regex-v1 token costs are measured. The candidate is returned only when direct
reference validation reconstructs the complete original public window and the FINAL candidate
strictly reduces BOTH characters and regex-v1 tokens. Every uncertainty, invalid reference or
failed net-gain check returns the original prompt byte for byte, with the reason traced.

This offline experiment does not establish equal model behavior. Scripted admission parity and
prompt-only reconstruction are measured separately from that unknown.
"""
import copy
import hashlib
import json
import re

from code_memory_global_trigger import ObservedDistiller
from tokeneconomizer.microskills.distiller import proposer_view


DIGEST_MARKER = "\n\nTask digests (chronological):\n"
SAME_AS = "same_as"
SAME_AS_NOTE_TEXT = (
    "Rendering note: same_as means the same observation as the referenced iid, from a "
    "distinct session; cite the current entry's own iid."
)
SAME_AS_NOTE = "\n\n" + SAME_AS_NOTE_TEXT
TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
TOKEN_METHOD = "regex-v1: Unicode \\w+|[^\\w\\s] over the exact final prompt"


def estimate_tokens(text):
    """The FakeRunner's regex-v1 prompt-token estimate, over the exact supplied text."""
    return len(TOKEN_RE.findall(text))


def _sha(prompt):
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _base_report(prompt):
    tokens = estimate_tokens(prompt)
    return {
        "status": "fail-open", "reason": "not-assessed",
        "chars_before": len(prompt), "chars_after": len(prompt),
        "tokens_before_estimated": tokens, "tokens_after_estimated": tokens,
        "prompt_sha256_before": _sha(prompt), "prompt_sha256_after": _sha(prompt),
        "digest_only_chars": len(prompt), "digest_only_tokens_estimated": tokens,
        "candidate_chars": len(prompt), "candidate_tokens_estimated": tokens,
        "candidate_sha256": _sha(prompt),
        "explanation_chars": 0, "explanation_tokens_estimated": 0,
        "explanation_added_to_candidate": False, "explanation_added_to_prompt": False,
        "digest_count": 0, "duplicate_occurrences": 0, "groups": [],
        "token_method": TOKEN_METHOD,
    }


def _fail(prompt, report, reason):
    """Return the original bytes while retaining any candidate-cost measurements."""
    report.update({
        "status": "fail-open", "reason": reason,
        "chars_after": len(prompt),
        "tokens_after_estimated": report["tokens_before_estimated"],
        "prompt_sha256_after": _sha(prompt),
        "explanation_added_to_prompt": False,
    })
    return prompt, report


def _evidence_keys(window, raw_window):
    """Canonical full-evidence keys, or raise when alignment is not exactly provable."""
    if not isinstance(window, list) or not isinstance(raw_window, list):
        raise ValueError("window-shape")
    if len(window) != len(raw_window):
        raise ValueError("window-length-mismatch")
    seen = set()
    keys = []
    for digest, commands in zip(window, raw_window):
        if not isinstance(digest, dict) or not isinstance(commands, (list, tuple)):
            raise ValueError("evidence-shape")
        iid = digest.get("iid")
        if not isinstance(iid, str) or not iid or iid in seen or SAME_AS in digest:
            raise ValueError("iid-or-reserved-key")
        seen.add(iid)
        if not all(isinstance(digest.get(key), str) for key in ("_cmd_blob", "_out_blob")):
            raise ValueError("private-blobs-unavailable")
        pairs = []
        for pair in commands:
            if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                    or not all(isinstance(value, str) for value in pair)):
                raise ValueError("raw-pair-shape")
            pairs.append((pair[0], pair[1]))
        if ("\n".join(command for command, _output in pairs) != digest["_cmd_blob"]
                or "\n".join(output for _command, output in pairs) != digest["_out_blob"]):
            raise ValueError("raw-window-alignment")
        public_private = {key: value for key, value in digest.items() if key != "iid"}
        keys.append(json.dumps({"digest": public_private, "raw": pairs},
                               ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return keys


def clean_digest_view(window, raw_window):
    """Return (rendering, report) without mutating the live window or raw evidence."""
    keys = _evidence_keys(window, raw_window)
    original = [proposer_view(digest) for digest in window]
    cleaned = []
    groups = []
    start = 0
    while start < len(window):
        end = start + 1
        while end < len(window) and keys[end] == keys[start]:
            end += 1
        cleaned.append(original[start])
        if end - start > 1:
            first_iid = window[start]["iid"]
            groups.append({"start": start, "end": end - 1, "occurrences": end - start})
            for index in range(start + 1, end):
                cleaned.append({"iid": window[index]["iid"], SAME_AS: first_iid})
        start = end
    report = {"digest_count": len(window),
              "duplicate_occurrences": sum(group["occurrences"] - 1 for group in groups),
              "groups": groups}
    return cleaned, report


def validate_compacted_view(original, cleaned):
    """Return None or a traced error after exact, direct, prompt-only reconstruction."""
    if not isinstance(cleaned, list) or len(cleaned) != len(original):
        return "same_as-window-mismatch"
    positions = {}
    for index, entry in enumerate(cleaned):
        if isinstance(entry, dict) and isinstance(entry.get("iid"), str):
            positions.setdefault(entry["iid"], []).append(index)
    full = {}
    seen = set()
    for index, (before, after) in enumerate(zip(original, cleaned)):
        if not isinstance(after, dict):
            return "same_as-window-mismatch"
        iid = after.get("iid")
        if not isinstance(iid, str) or not iid or iid in seen:
            return "same_as-iid-duplicate"
        if not isinstance(before, dict) or before.get("iid") != iid:
            return "same_as-window-order-mismatch"
        seen.add(iid)
        if SAME_AS not in after:
            if after != before:
                return "same_as-window-mismatch"
            full[iid] = copy.deepcopy(after)
            continue
        if set(after) != {"iid", SAME_AS}:
            return "same_as-window-mismatch"
        target = after[SAME_AS]
        if not isinstance(target, str) or not target or target not in positions:
            return "same_as-target-missing"
        if len(positions[target]) != 1:
            return "same_as-target-ambiguous"
        target_index = positions[target][0]
        if target_index >= index:
            return "same_as-target-not-earlier"
        target_entry = cleaned[target_index]
        if not isinstance(target_entry, dict) or SAME_AS in target_entry:
            return "same_as-target-not-direct"
        if target not in full:
            return "same_as-target-not-direct"
        restored = copy.deepcopy(full[target])
        restored["iid"] = iid
        if restored != before:
            return "same_as-window-reconstruction-mismatch"
    return None


def render_native_prompt(prompt, window, raw_window):
    """Return a strictly smaller validated rendering, or the original bytes with a reason."""
    report = _base_report(prompt)
    if prompt.count(DIGEST_MARKER) != 1:
        return _fail(prompt, report, "digest-marker-not-unique")
    start = prompt.index(DIGEST_MARKER) + len(DIGEST_MARKER)
    try:
        rendered, end = json.JSONDecoder().raw_decode(prompt, start)
        expected = [proposer_view(digest) for digest in window]
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
        return _fail(prompt, report, "digest-json-unavailable")
    if rendered != expected:
        return _fail(prompt, report, "prompt-window-mismatch")
    try:
        cleaned, cleaning = clean_digest_view(window, raw_window)
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return _fail(prompt, report, f"uncertain-evidence:{type(exc).__name__}")
    report.update(cleaning)
    if not cleaning["duplicate_occurrences"]:
        report.update({"status": "unchanged", "reason": "no-exact-adjacent-duplicate"})
        return prompt, report
    try:
        reference_error = validate_compacted_view(expected, cleaned)
        if reference_error:
            return _fail(prompt, report, reference_error)
        replacement = json.dumps(cleaned, indent=1)
        digest_only = prompt[:start] + replacement + prompt[end:]
        candidate = prompt[:start] + replacement + SAME_AS_NOTE + prompt[end:]
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return _fail(prompt, report, f"uncertain-rendering:{type(exc).__name__}")
    digest_only_tokens = estimate_tokens(digest_only)
    candidate_tokens = estimate_tokens(candidate)
    report.update({
        "digest_only_chars": len(digest_only),
        "digest_only_tokens_estimated": digest_only_tokens,
        "candidate_chars": len(candidate),
        "candidate_tokens_estimated": candidate_tokens,
        "candidate_sha256": _sha(candidate),
        "explanation_chars": len(candidate) - len(digest_only),
        "explanation_tokens_estimated": candidate_tokens - digest_only_tokens,
        "explanation_added_to_candidate": True,
    })
    failed = []
    if len(candidate) >= report["chars_before"]:
        failed.append("chars")
    if candidate_tokens >= report["tokens_before_estimated"]:
        failed.append("tokens")
    if failed:
        return _fail(prompt, report, "net-gain-required:" + "+".join(failed))
    report.update({
        "status": "cleaned", "reason": "exact-adjacent-duplicates+net-gain",
        "chars_after": len(candidate), "tokens_after_estimated": candidate_tokens,
        "prompt_sha256_after": _sha(candidate), "explanation_added_to_prompt": True,
    })
    return candidate, report


class ContextCleanupDistiller(ObservedDistiller):
    """Observed native distiller with the single experimental rendering variant."""

    def __init__(self, *args, **kwargs):
        self.render_reports = []
        super().__init__(*args, **kwargs)

    def _proposal_prompt(self):
        prompt = super()._proposal_prompt()
        cleaned, report = render_native_prompt(prompt, self.window, self.raw_window)
        self.render_reports.append(report)
        return cleaned


__all__ = [
    "ContextCleanupDistiller", "SAME_AS_NOTE", "SAME_AS_NOTE_TEXT", "TOKEN_METHOD",
    "clean_digest_view", "estimate_tokens", "render_native_prompt", "validate_compacted_view",
]
