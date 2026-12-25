.PHONY: lint format typecheck test test-cov run

lint:
	.venv/bin/ruff check app tests

format:
	.venv/bin/ruff format app tests

typecheck:
	.venv/bin/mypy

test:
	.venv/bin/pytest

test-cov:
	.venv/bin/pytest --cov=app --cov-report=term-missing --cov-fail-under=70

run:
	.venv/bin/uvicorn app.main:get_app --factory --reload --host 127.0.0.1 --port 8001
