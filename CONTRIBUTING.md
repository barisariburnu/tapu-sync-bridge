# Contributing to Tapu Sync Bridge

Thank you for your interest in contributing.

## How to Contribute

1. Fork the repository
2. Create a feature branch from `main`
3. Make your changes with clear commit messages
4. Add/update documentation when behavior changes
5. Open a Pull Request with a clear description

## Development Setup

```bash
pip install -e .
python -m compileall app
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Or run with Docker:

```bash
docker compose up --build
```

## Pull Request Guidelines

- Keep PRs focused and small when possible
- Explain **what** changed and **why**
- Include test/reproduction steps
- Ensure no secrets are committed (`.env`, passwords, DSNs)

## Code Style

- Follow existing project style and naming
- Prefer explicit, readable SQL and safe parameter binding
- Keep memory usage in mind for large MDB inputs (chunked processing)

## Issues

When opening an issue, include:
- Environment details
- Steps to reproduce
- Expected vs actual behavior
- Relevant logs/error output

Thanks for helping improve the project.
