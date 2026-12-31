#!/usr/bin/env bash
# review_sheets.sh DIR OUT : numbered contact sheets (6 photos each) for the look-over by eye.
set -euo pipefail
dir=$1 out=$2; mkdir -p "$out"; rm -f "$out"/sheet_*.jpg "$out"/index.txt
mapfile -d '' f < <(find "$dir" -maxdepth 1 -type f \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' \) -print0 | sort -z)
for i in "${!f[@]}"; do echo "$i: $(basename "${f[$i]}")"; done > "$out/index.txt"
make_sheet() { local n=$1 out=$2; shift 2; local a=() i=$((n * 6)); for p in "$@"; do a+=(-label "$i" "$p"); i=$((i + 1)); done
  nice magick montage -define jpeg:size=1600x1600 "${a[@]}" -auto-orient -tile 3x -geometry 840x840+4+4 -pointsize 28 "$(printf '%s/sheet_%02d.jpg' "$out" "$n")"; }
for ((n = 0; n * 6 < ${#f[@]}; n++)); do make_sheet "$n" "$out" "${f[@]:n*6:6}" & (( (n + 1) % 3 )) || wait; done; wait
echo "${#f[@]} photos, sheets in $out"
