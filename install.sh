#!/bin/sh

set -eu
: "${HOME:?HOME must be set}"
CDPATH= cd -P "$(dirname "$0")"

if ! cargo install --locked --path "$PWD/bernstein" --root "$HOME/.local"; then
    echo 'install.sh: Bernstein installation failed. Check the Cargo error above and make sure a working Rust toolchain is on PATH.' >&2
    exit 1
fi

mkdir -p "${HOME}/.config/wezterm"
mkdir -p "${HOME}/.config/wezterm/colors"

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
