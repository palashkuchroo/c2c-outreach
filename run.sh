#!/bin/sh
# Start the outreach console from the project's virtual environment.
cd "$(dirname "$0")" || exit 1
PYTHONWARNINGS=ignore exec .venv/bin/python main.py
