# Contributing to hummbl-physical-ai

Thank you for considering contributing to hummbl-physical-ai.

---

## Before You Start

1. **Read the AGENTS.md** for repo-specific conventions and rules.
2. **Open an issue first** for new features, breaking changes, or architectural questions.
3. **Check existing issues** — someone may already be working on the same thing.

---

## Development Setup

```bash
git clone https://github.com/hummbl-io/hummbl-physical-ai.git
cd hummbl-physical-ai

# Python projects
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate     # Windows
pip install -e ".[test]"
```

---

## Pull Request Process

1. **Branch naming:** `type/description` — e.g., `fix/bug-description`, `docs/update-readme`
2. **Commit format:** Conventional Commits — `fix:`, `feat:`, `docs:`, `test:`, `refactor:`
3. **PR description:** Include what changed and why, test plan, and any breaking changes.
4. **CI must pass:** All tests must pass before merge.
5. **One concern per PR:** Do not bundle unrelated changes.

---

## Code Standards

- Python 3.11+ syntax only (where applicable)
- Type hints required for public functions (where applicable)
- No `print()` statements in production code — use logging
- Every new feature needs tests
- Every bug fix needs a regression test

---

## Conventions

- **License:** Apache 2.0
- **Commit format:** Conventional Commits
- **Branch naming:** `type/agent/short-desc`
- **No AI attribution:** Do not add `Co-authored-by`, `Generated-by`, or equivalent AI/vendor attribution to commits.
- **Model neutrality:** Root governance is model-, provider-, and vendor-neutral.

---

## Questions?

- **Technical:** Open an issue with the `question` label
- **Security:** Email security@hummbl.io (do not open public issues for security concerns)
- **General:** Reach out on the HUMMBL governance bus or in GitHub discussions

---

**License:** Apache 2.0. By contributing, you agree that your contributions will be licensed under the same license.
