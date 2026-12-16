#!/bin/sh

set -eu
: "${HOME:?HOME must be set}"
CDPATH= cd -P "$(dirname "$0")"

target_dir="$PWD/bernstein/target"
if ! host=$(rustc --print host-tuple) || ! cargo build --release --locked --bin bernstein \
    --manifest-path "$PWD/bernstein/Cargo.toml" --target "$host" --target-dir "$target_dir"; then
    echo 'install.sh: Bernstein build failed. Check the error above and make sure Rust and Cargo are on PATH.' >&2
    exit 1
fi

mkdir -p "${HOME}/.config/wezterm"
mkdir -p "${HOME}/.config/wezterm/colors"

ln -sf "$target_dir/$host/release/bernstein" "${HOME}/.config/wezterm/bernstein-bin"
ln -sf "${PWD}/config.lua" "${HOME}/.config/wezterm/wezterm.lua"
ln -sf "${PWD}/tab_picker.lua" "${HOME}/.config/wezterm/tab_picker.lua"
ln -sf "${PWD}/pane_navigation.lua" "${HOME}/.config/wezterm/pane_navigation.lua"
ln -sf "${PWD}/nvim_rpc.lua" "${HOME}/.config/wezterm/nvim_rpc.lua"

for color in colors/*.toml
do
    ln -sf "${PWD}/${color}" "${HOME}/.config/wezterm/colors/"
done

for color in colors/*.lua
do
    ln -sf "${PWD}/${color}" "${HOME}/.config/wezterm/colors/"
done
