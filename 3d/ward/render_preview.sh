#!/usr/bin/env bash
# Escenario ampliado (3 camas + cuarto técnico). Renders de control (1280x800, 64 samples) y de la tarjeta.
#   bash 3d/ward/render_preview.sh          -> 3d/ward/preview_A..D.png
#   bash 3d/ward/render_preview.sh C        -> solo preview_C.png
#   bash 3d/ward/render_preview.sh card     -> 3d/ward/card.png (2000x1250, 128 samples + denoise; = vista de la web)
set -euo pipefail
cd "$(dirname "$0")/../.."
source 3d/blender_path.sh

run() { "$BLENDER" -b --factory-startup -P 3d/ward/build_ward.py -- "$@"; }

case "${1:-all}" in
  card) run --stage D --render 3d/ward/card.png --res 2000x1250 --samples 128 ;;
  all) for s in A B C D; do run --stage "$s" --render "3d/ward/preview_${s}.png" --res 1280x800 --samples 64; done ;;
  *) run --stage "$1" --render "3d/ward/preview_${1}.png" --res 1280x800 --samples 64 ;;
esac
