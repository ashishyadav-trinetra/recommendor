#!/bin/sh
# This script runs inside the container.
# By exporting PYTHONPATH here (in the shell), every child process
# — including uvicorn's spawned workers — inherits it automatically.
export PYTHONPATH=/project
cd /project
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
