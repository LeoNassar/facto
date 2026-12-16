#!/bin/sh
cd -- "$(dirname -- "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
    exec python3 -X utf8 demarrer.py "$@"
fi
printf '%s\n' 'Python 3.10 ou plus récent est nécessaire. Installez Python, puis relancez ce fichier.'
read -r response
exit 1
