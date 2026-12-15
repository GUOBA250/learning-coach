#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 scripts/check_public.py
python3 scripts/runtime_index.py
(cd packages/fullstack && npm test)
(cd packages/bridge && python3 -m unittest -q)
sh room/smoke.sh
codesign --verify --deep --strict room/dist/CoachRoom.app
python3 -m unittest discover -s tests -q
