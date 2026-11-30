.PHONY: setup test build-data bench api web demo

PYTHON ?= python
BACKEND_DIR = backend
FRONTEND_DIR = frontend
API_PORT ?= 8001
WEB_PORT ?= 5173

setup:
	$(PYTHON) -m pip install -r $(BACKEND_DIR)/requirements.txt
	cd $(FRONTEND_DIR) && npm install

test:
	cd $(BACKEND_DIR) && $(PYTHON) -m pytest
	cd $(FRONTEND_DIR) && npm run typecheck && npm run build

build-data:
	cd $(BACKEND_DIR) && $(PYTHON) -m vtf.cli build-data --output-dir ../data

bench:
	cd $(BACKEND_DIR) && $(PYTHON) -m vtf.cli bench --output-dir ../data
	cd $(BACKEND_DIR) && $(PYTHON) -m vtf.cli findings --data-dir ../data --output ../docs/FINDINGS.md

api:
	cd $(BACKEND_DIR) && $(PYTHON) -m uvicorn vtf.api:app --host 127.0.0.1 --port $(API_PORT)

web:
	cd $(FRONTEND_DIR) && VTF_API_PORT=$(API_PORT) npm run dev -- --host 127.0.0.1 --port $(WEB_PORT)

demo:
	$(PYTHON) -c "import os, shutil, subprocess, sys, time, webbrowser; npm = shutil.which('npm') or 'npm'; env = dict(os.environ, VTF_API_PORT='$(API_PORT)'); api = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'vtf.api:app', '--host', '127.0.0.1', '--port', '$(API_PORT)'], cwd='backend', env=env); web = subprocess.Popen([npm, 'run', 'dev', '--', '--host', '127.0.0.1', '--port', '$(WEB_PORT)'], cwd='frontend', env=env); url = 'http://127.0.0.1:$(WEB_PORT)/?page=scorer'; print('VTF Demo running -> Live Scorer:', url, '| API: http://127.0.0.1:$(API_PORT)'); time.sleep(2.0); webbrowser.open(url); \
try: api.wait(); web.wait() \
except KeyboardInterrupt: api.terminate(); web.terminate()"
