#!/bin/bash
# Stops this project's API and page, and empties its temporary folder. Nothing else on the machine is touched.

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

# This project's programs: started from its folder, running main.py or frontend/app.py
ours=()
for process in /proc/[0-9]*; do
    [ "$(readlink "$process/cwd" 2>/dev/null)" = "$root" ] || continue
    if tr '\0' '\n' < "$process/cmdline" 2>/dev/null | grep -qE '(^|/)(main\.py|frontend/app\.py|video-api)$'; then
        ours+=("${process#/proc/}")
    fi
done

# And what they started, such as ffmpeg
for pid in "${ours[@]}"; do
    for child in $(cat /proc/"$pid"/task/*/children 2>/dev/null); do ours+=("$child"); done
done

if [ ${#ours[@]} -eq 0 ]; then
    echo "Nothing of this project is running."
else
    echo "Stopping: ${ours[*]}"
    kill "${ours[@]}" 2>/dev/null
fi

rm -rf "$root"/temp/*
echo "Temporary files removed."
