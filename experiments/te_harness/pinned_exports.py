"""The two pinned SWE-bench exports, and the one digest that attests them.

`grading_audit` calibrates over the 277 frozen TE tasks by reading two JSON exports of the
pinned SWE-bench datasets:

    te-cl-verified.json       the 500 rows of `princeton-nlp/SWE-bench_Verified`
    te-historical-full.json   the 2 294 rows of `princeton-nlp/SWE-bench` (the full split)

Both carry answer keys (gold patch, problem statement, test patch), so they live outside git
-- `experiments/.native-runs/te136-inputs/`, which `.gitignore` excludes -- and a clean clone
has neither. A file NAME is therefore worth nothing on its own: a truncated or edited copy
dropped under the pinned name would otherwise be read as calibration truth.

The attestation is the **canonical-rows digest**, and this module is its only home: the audit
refuses an export whose digest differs, and `scripts/inventory_swebench_cl.py`,
`scripts/qualify_te_workload.py` and `scripts/derive_te_grading.py` import the same two
digests from here instead of restating them. The dependency runs one way only -- the library
never imports from `scripts/`.

Why the rows and not the raw bytes: the digest is over the decoded rows re-serialised
canonically (`sort_keys`, `,`/`:` separators, UTF-8, no ASCII escaping), so it is a statement
about the DATA. A changed, truncated or substituted row set is refused; a re-indented copy of
the same rows is not a substitution and stays readable. Measured on the archived files,
2026-12-10, for provenance: `te-cl-verified.json` is 8 115 204 bytes (raw sha256
`b087b5dad72b3e765a6cf93a9e7d516d8796698a0fd358abb73c6627df19f66e`),
`te-historical-full.json` 45 900 104 bytes (raw sha256
`f7f1396965cde9e7cd758a5062c4a198853d032aa22f468a041e66fd4cd5f9bb`).

The sources are pinned to a dataset revision, never to "latest".

Standard library only, no I/O at import, no `swebench` import, no network.
"""
from __future__ import annotations

import hashlib
import json

__all__ = [
    "FULL_ROWS_SHA",
    "PINNED_EXPORTS",
    "VERIFIED_ROWS_SHA",
    "canonical_sha256",
]


def canonical_sha256(value):
    """The digest of `value` as canonically serialised rows -- the pin's own definition.

    `sort_keys` and the two separators make the digest independent of the JSON indentation a
    dataset dump happened to use; `ensure_ascii=False` keeps a non-ASCII problem statement
    hashed as the character it is rather than as its escape.
    """
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# One entry per export name `grading_audit.EXPORT_NAMES` reads. The digest is the gate; the
# source and revision are what an attested file is then allowed to say it came from.
PINNED_EXPORTS = {
    "te-cl-verified.json": {
        "source": "princeton-nlp/SWE-bench_Verified",
        "revision": "c104f840cc67f8b6eec6f759ebc8b2693d585d4a",
        "canonical_rows_sha256":
            "e1b70254514c107a92a37514ee94faae646baed60f97bd535097bb910d042df5",
    },
    "te-historical-full.json": {
        "source": "princeton-nlp/SWE-bench",
        "revision": "e48e2bd1e9fecd5bbd641e9414ac59da9f2e69f6",
        "canonical_rows_sha256":
            "aee12e480114895142b1697d94d3aec0feeb3510516965231c79f8bf57ca01ff",
    },
}

VERIFIED_ROWS_SHA = PINNED_EXPORTS["te-cl-verified.json"]["canonical_rows_sha256"]
FULL_ROWS_SHA = PINNED_EXPORTS["te-historical-full.json"]["canonical_rows_sha256"]
