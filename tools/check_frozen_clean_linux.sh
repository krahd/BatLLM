#!/usr/bin/env bash
# Opt-in hosted Linux rootfs boot check; no installer or GUI is invoked.
set -euo pipefail
if [[ $# != 1 || ! -d "$1" ]]; then
    echo "Supply the extracted frozen candidate directory." >&2
    exit 2
fi
candidate=$(realpath -- "$1")
if [[ "$candidate" == *','* || "$candidate" == *$'\n'* ]]; then
    echo "Unsupported candidate mount path." >&2
    exit 2
fi
for name in BatLLM BatLLM-Analyzer BatLLM-Helper; do
    test -f "$candidate/$name/$name"
    test -x "$candidate/$name/$name"
done
# Pull the official reference rootfs, then run the exact resolved local image.
image=docker.io/library/ubuntu:24.04
docker pull --platform linux/amd64 "$image"
image_id=$(docker image inspect --format '{{.Id}}' "$image")
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
echo "Clean Linux boot image: $image_id"
docker image inspect --format '{{json .RepoDigests}}' "$image_id"
docker run --rm --pull=never --platform linux/amd64 \
    --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges \
    --user 65534:65534 --pids-limit=128 --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
    --mount "type=bind,source=$candidate,target=/candidate,readonly" \
    --workdir /tmp --env HOME=/tmp/batllm-home --env BATLLM_HOME=/tmp/batllm-home/state \
    --env KIVY_WINDOW=mock --env KIVY_NO_ARGS=1 \
    "$image_id" /bin/sh -eu -c '
        export PATH=/usr/local/bin:/usr/bin:/bin
        test "$(id -u)" -ne 0
        test ! -w /candidate
        test "$(uname -m)" = x86_64
        . /etc/os-release
        test "$ID" = ubuntu
        test "$VERSION_ID" = 24.04
        getconf GNU_LIBC_VERSION
        for executable in python python3 python3.12 ollama; do
            if command -v "$executable" >/dev/null 2>&1; then
                echo "Unexpected ambient executable: $executable" >&2
                exit 1
            fi
        done
        test -z "$(find /usr/bin /usr/local/bin -maxdepth 1 -name "python[0-9]*" -print -quit)"
        mkdir -p "$HOME"
        for name in BatLLM BatLLM-Analyzer BatLLM-Helper; do
            test ! -w "/candidate/$name/$name"
            timeout --kill-after=5s 75s "/candidate/$name/$name" --packaging-self-test
            echo "Clean rootfs boot passed: $name"
        done
    '
