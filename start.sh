#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
.venv/bin/python -m pip install -q --disable-pip-version-check --upgrade -r requirements.txt
exec .venv/bin/python -m grabdeck
