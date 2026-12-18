#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Заполните .env и запустите ещё раз."
  if [ "$(uname)" = Darwin ]; then open -e .env; fi
  exit 0
fi
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install -r requirements.txt
exec .venv/bin/python main.py
