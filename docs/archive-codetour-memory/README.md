# CodeTour memory archive

CodeTour used to carry a memory engine: Memory Functions and Methods, Knowledge Entries with
their evidence contracts, a Knowledge CLI and MCP surface, and a research harness that
consolidated findings into that memory. It no longer does — spec #304 removed the engine, spec #320
and ADR 0057 removed the MCP transport and the Run State — and the vocabulary, the example
entries, the measurement protocol and the campaign artefacts describing it were still sitting in
the CodeTour repository, presented there as active documentation.

`maurice30120/codetour#357` moved them here, verbatim, because the engine they describe now lives
in this repository. Nothing was rewritten: the files are the bytes CodeTour tracked at commit
d7172e1, and their own cross-references still name CodeTour paths.

| Path | Contents |
|---|---|
| `glossary-memory-and-research.md` | the memory, Knowledge and research-harness vocabulary that `codetour/CONTEXT.md` used to define |
| `knowledge-exemple/` | the two example Knowledge entries (`README.md`, `faits-2026-11-25.md`) and their evidence proofs |
| `measurement/` | the Knowledge consolidation protocol, its case sheet and its record template |
| `specs/` | `spec-288-knowledge-composees.md` and `spec-313-campagne-memoire-tokens.md` |
| `research-reports/` | the seven 2026-11-15/17 research reports on procedural and scoped memory, token comparison and the Knowledge skill |
| `tours/` | the twelve `knowledge-pi-20261127-*` campaign Tours |

The campaign runs themselves, their reports and the 2026-11-27 benchmarks are in
`../../experiments/codetour-campaigns/` and `../campagne-*`; the ADRs that decided this engine stay
in `codetour/docs/adr/` as the historical record of the decisions, not of the code.
