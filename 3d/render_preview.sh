#!/usr/bin/env bash
# Renders de control por etapa (1280x720, 64 samples) y render final.
#   bash 3d/render_preview.sh            -> preview_A..D.png
#   bash 3d/render_preview.sh C          -> solo preview_C.png
#   bash 3d/render_preview.sh final      -> final.png (2560x1440, 128 samples + denoise)
#   bash 3d/render_preview.sh card       -> card.png (2000x1250, encuadre centrado para la tarjeta de Servicios)
set -euo pipefail
cd "$(dirname "$0")/.."
source 3d/blender_path.sh

run() { "$BLENDER" -b --factory-startup -P 3d/build_scene.py -- "$@"; }

case "${1:-all}" in
  final) run --stage D --render 3d/final.png --res 2560x1440 --samples 128 ;;
  card) run --stage D --frame card --render 3d/card.png --res 2000x1250 --samples 128 ;;
  all) for s in A B C D; do run --stage "$s" --render "3d/preview_${s}.png" --res 1280x720 --samples 64; done ;;
  *) run --stage "$1" --render "3d/preview_${1}.png" --res 1280x720 --samples 64 ;;
esac
