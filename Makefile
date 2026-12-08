.PHONY: lint type test ci install check audit

PYTEST_ARGS ?=

install:
	pip install -r requirements/dev.txt

lint:
	ruff check .
	ruff format .

type:
	mypy .

check:
	python manage.py check
	python manage.py makemigrations --check --dry-run

test:
	pytest $(PYTEST_ARGS) --cov --cov-report=term-missing:skip-covered --cov-report=xml

audit:
	python -m pip_audit -r requirements/dev.txt -r requirements/prod.txt --progress-spinner off

ci:
	ruff check .
	ruff format --check .
	mypy .
	$(MAKE) check
	$(MAKE) test
