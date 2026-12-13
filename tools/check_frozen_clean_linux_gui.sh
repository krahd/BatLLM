#!/usr/bin/env bash
# Opt-in, disposable Linux display acceptance; no Ollama installation or inference.
set -euo pipefail
if [[ $# != 2 || ! -d "$1" || ! -f "$2" || -L "$2" || ! -s "$2" ]]; then
    echo "Supply the extracted frozen candidate directory and verified synthetic session." >&2
    exit 2
fi
candidate=$(realpath -- "$1")
fixture=$(realpath -- "$2")
if [[ "$candidate" == *','* || "$candidate" == *$'\n'* || "$fixture" == *','* || "$fixture" == *$'\n'* ]]; then
    echo "Unsupported candidate or fixture mount path." >&2
    exit 2
fi
for name in BatLLM BatLLM-Analyzer BatLLM-Helper; do
    test -f "$candidate/$name/$name"
    test -x "$candidate/$name/$name"
done
fixture_digest=$(sha256sum < "$fixture")
# Separate from the minimal rootfs boot check: provide only OS display libraries.
base=docker.io/library/ubuntu:24.04
docker pull --platform linux/amd64 "$base"
base_digest=$(docker image inspect --format '{{index .RepoDigests 0}}' "$base")
[[ "$base_digest" =~ ^(ubuntu|docker\.io/library/ubuntu)@sha256:[0-9a-f]{64}$ ]]
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
docker build --platform linux/amd64 --pull=false --iidfile "$scratch/image-id" - <<DOCKERFILE
FROM $base_digest
RUN apt-get update && apt-get install -y --no-install-recommends xvfb xauth mesa-utils libgl1 libgl1-mesa-dri libglx-mesa0 libegl1 libegl-mesa0 libxkbcommon0 libxkbcommon-x11-0 libxrandr2 libxcursor1 libxi6 libxinerama1 libxss1 libasound2t64 libpulse0 libmtdev1 && rm -rf /var/lib/apt/lists/*
DOCKERFILE
image_id=$(cat "$scratch/image-id")
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
echo "Linux display rootfs: $image_id (base $base_digest)"
docker run --rm --pull=never --platform linux/amd64 \
    --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges \
    --user 65534:65534 --pids-limit=128 --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
    --mount "type=bind,source=$candidate,target=/candidate,readonly" \
    --mount "type=bind,source=$fixture,target=/fixture-session.json,readonly" \
    --env BATLLM_FIXTURE_SHA256="$fixture_digest" \
    --workdir /tmp --env HOME=/tmp/batllm-home --env OLLAMA_MODELS=/tmp/ollama-models \
    --env XDG_RUNTIME_DIR=/tmp/batllm-runtime --env LC_ALL=C \
    --env KIVY_WINDOW=sdl2 --env KCFG_GRAPHICS_MULTISAMPLES=0 --env KIVY_NO_ARGS=1 \
    --env LIBGL_ALWAYS_SOFTWARE=1 --env LP_NUM_THREADS=2 \
    --env BATLLM_WINDOW_TEST_DIAGNOSTIC=/tmp/startup-diagnostic.txt \
    "$image_id" /bin/bash -euc '
        export PATH=/usr/local/bin:/usr/bin:/bin
        test "$(id -u)" -ne 0
        test ! -w /candidate
        test -r /fixture-session.json
        test ! -w /fixture-session.json
        test "$(sha256sum < /fixture-session.json)" = "$BATLLM_FIXTURE_SHA256"
        test "$(uname -m)" = x86_64
        . /etc/os-release
        test "$ID" = ubuntu
        test "$VERSION_ID" = 24.04
        getconf GNU_LIBC_VERSION
        dpkg-query -W xvfb mesa-utils libgl1-mesa-dri libglx-mesa0
        for executable in python python3 python3.12 ollama; do
            if command -v "$executable" >/dev/null 2>&1; then
                echo "Unexpected ambient executable: $executable" >&2
                exit 1
            fi
        done
        interpreters=$(find /usr/bin /usr/local/bin -maxdepth 1 -name "python[0-9]*" -print -quit)
        test -z "$interpreters"
        mkdir -p "$HOME" "$OLLAMA_MODELS"
        mkdir -m 700 "$XDG_RUNTIME_DIR"
        require_refusal() {
            status=0
            observation=$(timeout 10s bash -c "exec 3<>/dev/tcp/127.0.0.1/11434" 2>&1) || status=$?
            if [[ "$status" != 1 || "$observation" != *"Connection refused"* ]]; then
                echo "Expected an observed connection refusal, not a timeout or listener." >&2
                exit 1
            fi
        }
        require_empty_store() {
            test -d "$OLLAMA_MODELS"
            test ! -L "$OLLAMA_MODELS"
            entries=$(find "$OLLAMA_MODELS" -mindepth 1 -print -quit)
            test -z "$entries"
            test ! -e "$HOME/.ollama/models"
            test ! -L "$HOME/.ollama/models"
        }
        require_refusal
        require_empty_store
        test ! -w /candidate/BatLLM/BatLLM
        run_display() {
            glxinfo -B > /tmp/glxinfo.txt 2>&1
            cat /tmp/glxinfo.txt
            grep -q "^direct rendering: Yes" /tmp/glxinfo.txt
            grep -Eiq "^OpenGL renderer string: (llvmpipe|softpipe|swrast|Software Rasterizer)" /tmp/glxinfo.txt
            LIBGL_DEBUG=verbose LD_DEBUG=libs,versions LD_DEBUG_OUTPUT=/tmp/batllm-loader \
                "$@"
        }
        # xvfb-run is a POSIX shell script; dash strips exported Bash functions.
        # Pass the fixed definition explicitly rather than relying on environment import.
        run_checked_display() {
            local display_command result
            display_command=$(declare -f run_display)
            result=0
            timeout --kill-after=5s 80s xvfb-run -a -e /tmp/xvfb-error.txt \
                -s "-screen 0 1280x960x24 -nolisten tcp +extension GLX -noreset" \
                /bin/bash -euc "$display_command; run_display \"\$@\"" bash "$@" || result=$?
            if [[ "$result" != 0 || -e "$BATLLM_WINDOW_TEST_DIAGNOSTIC" ]]; then
                for log in /tmp/glxinfo.txt /tmp/xvfb-error.txt "$BATLLM_WINDOW_TEST_DIAGNOSTIC"; do
                    if [[ -f "$log" ]]; then tail -c 16384 -- "$log" >&2; fi
                done
                shopt -s nullglob
                for log in /tmp/batllm-loader.*; do
                    grep -Ei "(libGL|libstdc\+\+|libLLVM|libdrm|libgbm|swrast|libX11|libzstd|version lookup error|symbol lookup error)" "$log" | tail -n 100 >&2 || true
                done
                exit 1
            fi
            test "$result" = 0
        }
        run_checked_display /candidate/BatLLM/BatLLM --packaging-startup-test 11434 missing
        require_refusal
        require_empty_store
        if command -v ollama >/dev/null 2>&1; then exit 1; fi
        echo "Clean display rootfs: missing runtime declined, setup reinspected, gameplay accessible."
        export BATLLM_WINDOW_TEST_SESSION=/fixture-session.json
        export BATLLM_WINDOW_TEST_DIAGNOSTIC=/tmp/analyser-diagnostic.txt
        run_checked_display /candidate/BatLLM-Analyzer/BatLLM-Analyzer --packaging-window-test 11434
        require_refusal
        require_empty_store
        test "$(sha256sum < /fixture-session.json)" = "$BATLLM_FIXTURE_SHA256"
        if command -v ollama >/dev/null 2>&1; then exit 1; fi
        echo "Clean display rootfs: standalone analyser replayed the verified synthetic session without Ollama or Python."
    '
test "$(sha256sum < "$fixture")" = "$fixture_digest"
