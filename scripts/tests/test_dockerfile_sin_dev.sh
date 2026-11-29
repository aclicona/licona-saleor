#!/bin/sh
# test_dockerfile_sin_dev.sh — la imagen de producción no lleva el grupo `dev` (B-2661).
#
# Afirma cosas que solo valen juntas: todo `uv sync` del Dockerfile lleva `--no-dev`;
# `openpyxl` es dependencia principal (la exportación XLSX de saleor/csv lo importa a
# través de petl, en ejecución: sin él la imagen arranca y la exportación falla); y el
# código de producción no importa de `tests.fixtures` (que importa pytest).
# Uso: sh scripts/tests/test_dockerfile_sin_dev.sh

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 2
RAIZ="$DIR/../.."
FALLOS=0
verifica() { # <nombre> <exit code>
  if [ "$2" -eq 0 ]; then echo "ok   - $1"; else echo "FAIL - $1"; FALLOS=$((FALLOS + 1)); fi
}
# openpyxl_en <principales|dev> -> exit 0 si está declarado ahí
openpyxl_en() {
  python3 -c '
import re, sys, tomllib
with open(sys.argv[1], "rb") as f:
    d = tomllib.load(f)
deps = d["project"]["dependencies"] if sys.argv[2] == "principales" else d["dependency-groups"]["dev"]
sys.exit(0 if any(re.match(r"openpyxl(?![\w.-])", x) for x in deps) else 1)
' "$RAIZ/pyproject.toml" "$1"
}

SYNCS=$(grep -v '^[[:space:]]*#' "$RAIZ/Dockerfile" | grep 'uv sync')
verifica "Dockerfile instala con 'uv sync'" "$([ -n "$SYNCS" ]; echo $?)"
verifica "todo 'uv sync' del Dockerfile lleva --no-dev" "$([ -n "$SYNCS" ] && ! printf '%s\n' "$SYNCS" | grep -qvE -- '--no-dev([[:space:]]|$)'; echo $?)"
verifica "openpyxl es dependencia principal" "$(openpyxl_en principales; echo $?)"
openpyxl_en dev; EN_DEV=$?
verifica "openpyxl no está en el grupo dev" "$([ "$EN_DEV" -eq 1 ]; echo $?)"

# `tests/fixtures/` importa pytest: si el código de producción importa de ahí, el comando o
# módulo falla en la imagen (así fallaba `createsuperuser`).
USOS=$(grep -rnE --include='*.py' --exclude-dir=tests --exclude=conftest.py \
  '^[[:space:]]*(from|import) [.[:alnum:]_]*tests\.fixtures' "$RAIZ/saleor")
[ -z "$USOS" ] || printf '%s\n' "$USOS"
verifica "ningún módulo de producción importa de tests.fixtures" "$([ -d "$RAIZ/saleor" ] && [ -z "$USOS" ]; echo $?)"

if [ "$FALLOS" -gt 0 ]; then
  echo "$FALLOS comprobación(es) fallaron."
  exit 1
fi
echo "Todas las comprobaciones pasaron."
