#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
scratch=$(mktemp -d)
export ROOM_SMOKE_ROOT="$scratch/Practice"
trap 'rm -rf "$scratch"; sh room/build.sh' EXIT
node room/test-cases.js
SWIFT_FLAGS="-D SMOKE" sh room/build.sh
room_app=room/dist/CoachRoom.app/Contents/MacOS/CoachRoom
ROOM_SMOKE_STAGE=fresh "$room_app"
ROOM_SMOKE_STAGE=restart "$room_app"
python3 -m room.check_room prepare
ROOM_SMOKE_STAGE=host "$room_app"
python3 -m room.check_room check
