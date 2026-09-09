# DOCTRINE.md — hummbl-physical-ai

**Status:** v0.1
**Steward:** HUMMBL Research Institute

## 1. Thesis

hummbl-physical-ai is physical-AI safety research. HUMMBL physical-AI research. Drivers, MHS study, and safety primitives for embodied AI systems. The core bet is that physical-AI safety research should be built with stdlib-only, dependency-free, and embeddable principles where applicable, following the HUMMBL governance framework.

## 2. Conceptual vocabulary

- **hummbl-physical-ai** — physical-AI safety research
- **Technology** — Python 3.11+, pytest
- **Modules** — drivers/, mhs-study/, tests/, hummbl_physical_ai/

## 3. Design principles

1. **Stdlib-only where applicable.** The codebase runs on Python 3.11+ with no third-party runtime deps where applicable, so it is auditable and supply-chain-safe.
2. **Proven before shipped.** Features are extracted only after surviving production or research validation.
3. **Receipt-evidenced.** Governance actions produce KRINEIA receipts for auditability.
4. **Fast-fail, never hang.** The system degrades gracefully rather than blocking indefinitely.
5. **Compliance-mappable.** Governed actions map to standard compliance frameworks where applicable.

## 4. Boundaries

hummbl-physical-ai provides physical-AI safety research capabilities. It does not define governance runtime logic (that is hummbl-governance), mental model operators (that is hummbl-research), or fleet orchestration (that is hummbl-production).

## 5. Open questions

- How should the system scale as the HUMMBL fleet grows?
- What integration points with other HUMMBL repos are needed?
- How can compliance mapping stay current as frameworks evolve?
