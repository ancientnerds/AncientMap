#!/usr/bin/env bash
# chain.sh LIST : the prepared writes of LIST one after the other, from 04:46 UTC on. A line of LIST is
#   name <TAB> text the last lines must hold <TAB> command
# Stops at the first step that ends unclean or without its text; a finished step (logs/<name>.done) is passed over,
# so the chain goes on where it stopped when it is started again.
cd /c/PythonProjects/AncientMap; export PYTHONIOENCODING=utf-8
G=output/remediation/final-2026-12-21/drivers/chain/logs
while h=$(date -u +%H%M); [ "$h" -ge 0205 ] && [ "$h" -lt 0446 ]; do sleep 20; done
while IFS=$'\t' read -r name want cmd <&3; do
  [ -n "$name" ] || continue; case "$name" in \#*) continue;; esac
  [ -f "$G/$name.done" ] && { echo "$name: done before"; continue; }
  bash -c "$cmd" > "$G/$name.log" 2>&1 </dev/null; rc=$?
  if [ $rc = 0 ] && tail -n 20 "$G/$name.log" | grep -qF -- "$want"; then date -u +%FT%TZ > "$G/$name.done"; echo "$(date -u +%T) $name: clean"
  else echo "$(date -u +%T) $name: UNCLEAN rc $rc"; tail -n 14 "$G/$name.log" | cut -c1-500; exit 1; fi
done 3< "$1"
echo "CHAIN DONE $1"
