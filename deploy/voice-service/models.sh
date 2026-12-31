#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${1:?model directory required}
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$root/small"
cd "$root"
while read -r hash file; do
    if [[ -e $file || -L $file ]]; then
        [[ -f $file && ! -L $file ]] || exit 1
        printf '%s  %s\n' "$hash" "$file" | sha256sum -c -
        continue
    fi
    case "$file" in
        three.gguf) source=Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/7dabda4d13d513e3e842b20f0d435c732f172cbe/qwen2.5-3b-instruct-q4_k_m.gguf ;;
        small/*) source=Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/${file#small/} ;;
        *) exit 1 ;;
    esac
    part=$(mktemp "$file.part.XXXXXXXX")
    trap 'rm -f -- "$part"' EXIT
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 15 \
        "https://huggingface.co/$source" -o "$part"
    printf '%s  %s\n' "$hash" "$part" | sha256sum -c -
    ln "$part" "$file"
    unlink "$part"
    trap - EXIT
done < "$here/models.sha256"
