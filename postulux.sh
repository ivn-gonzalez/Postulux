#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install playwright python-jobspy; }
exec .venv/bin/python programa/app/app.py
