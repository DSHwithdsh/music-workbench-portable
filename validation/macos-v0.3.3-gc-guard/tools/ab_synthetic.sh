#!/bin/bash
# Runs the synthetic-trigger A/B: original package first, then the candidate package,
# with identical environment, steps and round structure.
set -u
cd /Volumes/RC20/DSH/AMDL
OUT=evidence/phaseC
mkdir -p "$OUT"
ORIG="/Volumes/MusicWorkbench v0.3.3 1/MusicWorkbench.app"
CAND="/Volumes/MusicWorkbench v0.3.3 candidate/MusicWorkbench.app"
ROUNDS="${ROUNDS:-3}"; IDLE="${IDLE:-60}"; DELAY="${DELAY:-20}"

./tools/repro2.sh "$ORIG" original-synthetic "$ROUNDS" "$IDLE" "$OUT" synthetic "$DELAY"
sleep 10
./tools/repro2.sh "$CAND" candidate-synthetic "$ROUNDS" "$IDLE" "$OUT" synthetic "$DELAY"
echo "A/B done"
