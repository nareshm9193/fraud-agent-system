# One environment for everything: data generator, Decision API and dashboard.
PY := .venv/bin/python

setup:            ## create .venv and install all three packages (editable)
	uv venv -p 3.12 .venv
	uv pip install -p .venv -e "./data-generator[dev]" -e "./decision-api[dev]" -e "./dashboard[dev]"

dashboard:        ## dashboard + real Decision API on http://localhost:8800
	.venv/bin/fraud-dashboard

api:              ## Decision API on its own on http://localhost:8000
	cd decision-api && ../.venv/bin/uvicorn decision_api.app:app --port 8000

test:             ## all unit and API tests
	cd data-generator && ../$(PY) -m pytest -q
	cd decision-api && ../$(PY) -m pytest -q
	$(PY) -m pytest -q dashboard/tests

e2e:              ## browser walk-through with screenshots (dashboard must be running)
	$(PY) dashboard/tests/e2e_browser.py docs/screenshots

pages:            ## static preview of the dashboard for GitHub Pages, written to site/
	$(PY) dashboard/scripts/build_static.py site

.PHONY: setup dashboard api test e2e pages
