#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel 2>/dev/null) || {
    printf '%s\n' 'Erreur : lancez ce script depuis un depot Git.' >&2
    exit 1
}

git -C "$repo_root" config --local user.name 'hakkrak10-crypto'
git -C "$repo_root" config --local user.email 'hakkrak10@gmail.com'
git -C "$repo_root" config --local core.hooksPath .githooks

printf '%s\n' 'Configuration Git locale appliquee pour ce depot.'
