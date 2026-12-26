#!/bin/sh
# runjobs.sh jobsfile out.jsonl : one "KIND SW" per line
while read k s || [ -n "$k" ]; do python3 "$(dirname "$0")/patchcheck.py" "$k" "$s" "$2"; done < "$1"
