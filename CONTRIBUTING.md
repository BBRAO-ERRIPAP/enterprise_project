# Contributing Guide

Thank you for considering a contribution to the Enterprise Platform.

## Development Setup

```bash
git clone <repo>
cd enterprise_project
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in local values
```

## Branch Strategy

| Branch | Purpose |
|---|---|
| `main` | Production-ready code only. Protected. |
| `develop` | Integration branch. PRs merge here first. |
| `feature/*` | New features |
| `fix/*` | Bug fixes |
| `chore/*` | Tooling, dependencies, docs |

## Pull Request Checklist

- [ ] Tests added / updated for changed behaviour
- [ ] All existing tests pass (`python -m pytest`)
- [ ] No new `ruff` lint errors
- [ ] Docstrings added for public functions
- [ ] CHANGELOG.md updated under `[Unreleased]`
- [ ] No secrets or credentials committed

## Commit Message Format

```
type(scope): short description

Longer explanation if needed.

Refs: #issue-number
```

Types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`

## Running Tests

```bash
# All tests
python -m pytest

# Unit only (fast)
python -m pytest tests/unit/ -v

# Integration
python -m pytest tests/integration/ -v

# With coverage
python -m pytest --cov=src --cov-report=term-missing
```

## Code Standards

- Follow PEP 8 (enforced by `ruff`)
- Maximum line length: 100 characters
- All public functions must have docstrings
- No hardcoded values — use `src/core/config.py`
- Log all significant operations
