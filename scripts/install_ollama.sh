#!/usr/bin/env bash
# Rootless, CPU-only Ollama install (no sudo required).
#
# The official bundle is ~1.4 GB compressed and mostly CUDA/ROCm/Vulkan payload.
# This extracts only the CPU backend, so the installed tree is ~60 MB.
#
#   ./scripts/install_ollama.sh                    # installs to ~/opt/ollama
#   PREFIX=/opt/foo ./scripts/install_ollama.sh    # custom location
#   OLLAMA_VERSION=0.40.3 ./scripts/install_ollama.sh
#
# Then:
#   ~/opt/ollama/bin/ollama serve &
#   ~/opt/ollama/bin/ollama pull llama3.2:1b
#
# and point the engine at it:
#   gfa categorize --provider rules --provider ollama
set -euo pipefail

PREFIX="${PREFIX:-$HOME/opt/ollama}"
ARCH="${ARCH:-amd64}"
VERSION="${OLLAMA_VERSION:-}"

URL="https://ollama.com/download/ollama-linux-${ARCH}.tar.zst"
if [ -n "$VERSION" ]; then
    URL="https://github.com/ollama/ollama/releases/download/v${VERSION}/ollama-linux-${ARCH}.tar.zst"
fi

if ! command -v zstd >/dev/null 2>&1; then
    echo "error: zstd is required to decompress .tar.zst" >&2
    exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "downloading $URL"
curl -fL --retry 3 --retry-delay 2 -o "$tmp/ollama.tar.zst" "$URL"

mkdir -p "$PREFIX"
echo "extracting (CPU-only) to $PREFIX"
tar -C "$PREFIX" \
    --exclude='lib/ollama/cuda_v12*' \
    --exclude='lib/ollama/cuda_v13*' \
    --exclude='lib/ollama/vulkan*' \
    --exclude='lib/ollama/rocm*' \
    -xf "$tmp/ollama.tar.zst"

echo "installed: $("$PREFIX/bin/ollama" --version 2>&1 | tail -1)"
echo
echo "add to PATH:  export PATH=\"$PREFIX/bin:\$PATH\""
echo "start it:     $PREFIX/bin/ollama serve &"
echo "pull a model: $PREFIX/bin/ollama pull llama3.2:1b"
