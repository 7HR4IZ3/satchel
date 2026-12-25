#!/bin/sh
# Builds the window into build/. Needs Clang, Blood 0.0.22, and wgpu-native v29 in
# ~/.local/wgpu-native with its wgpu-cc wrapper (setup.sh puts them there).
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH" BLOOD_CC="$HOME/.local/wgpu-native/wgpu-cc"
mkdir -p build
blood build satchel.main -o build/satchel-window
rm -rf build/fonts && cp -r app/fonts build/fonts
