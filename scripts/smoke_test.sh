#!/usr/bin/env bash
# this_file: scripts/smoke_test.sh
#
# Install a built wheel in isolation, explode a sample with it, and run the
# result. Releases up to 1.0.3 shipped without any code; this catches that.
#
# Usage: scripts/smoke_test.sh dist/pyxplod-1.2.3-py3-none-any.whl

set -euo pipefail
wheel="$(realpath "$1")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work" # Away from the checkout, so that only the wheel can provide pyxplod.

mkdir in
printf 'RATE = 2\n\ndef double(x):\n    return x * RATE\n\nclass Item:\n    price = double(21)\n' >in/shop.py

for method in files dirs; do
  uv run --isolated --no-project --with "$wheel" pyxplod in "out_$method" --method "$method"
  result="$(uv run --isolated --no-project python -c "import sys; sys.path.insert(0, 'out_$method'); from shop import Item; print(Item.price)")"
  [[ "$result" == 42 ]] || { echo "error: --method $method gave '$result'" >&2; exit 1; }
done
echo "Smoke test passed: $(basename "$wheel")"
