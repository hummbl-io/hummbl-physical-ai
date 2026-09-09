# CLAUDE.md

## Project

**hummbl-physical-ai** — HUMMBL physical-AI research. Drivers, MHS study, and safety primitives for embodied AI systems.

## Commands

```bash
# Setup (Python projects)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[test]"

# Run tests
python -m pytest tests/ -v

# Lint
ruff check .
```

## Architecture

drivers/, mhs-study/, tests/, hummbl_physical_ai/

## Technology

Python 3.11+, pytest

## Key Conventions

- Python 3.11+ required (where applicable)
- Zero third-party runtime dependencies (stdlib only) where applicable
- Conventional Commits format
- Branch naming: `type/agent/short-desc`
- Apache 2.0 license
- No AI agent attribution in commits
- Model-, provider-, and vendor-neutral governance

## CI

GitHub Actions runs on every PR and push to main. CI must pass before merge.

## Related Repos

- **hummbl-governance** — Governance primitives and HUMMBL Repo Standard
- **hummbl-research** — Mental model framework (where applicable)
