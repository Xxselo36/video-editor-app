#!/usr/bin/env bash
# Loudness for posting: raises the sound of a rendered video (5 dB unless a third
# argument says otherwise) and holds its peaks at -1.5 dB, which puts the narrated
# videos at about -16 LUFS. The picture is copied untouched.
#
#   scripts/master.sh out/genie.mp4 out/genie-tiktok.mp4 [dB]
set -euo pipefail
ffmpeg -v error -y -i "$1" -c:v copy -af "volume=${3:-5}dB,alimiter=limit=0.841:attack=5:release=80:level=false" -c:a aac -b:a 192k "$2"
