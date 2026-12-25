#!/bin/sh
# Writes dist/aniwaffle-voice.ankiaddon, the file Anki installs.
set -e
cd "$(dirname "$0")/aniwaffle_voice"
mkdir -p ../dist
rm -f ../dist/aniwaffle-voice.ankiaddon
python3 -m zipfile -c ../dist/aniwaffle-voice.ankiaddon ./*.py manifest.json config.json config.md
