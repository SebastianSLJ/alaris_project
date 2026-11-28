#!/usr/bin/env bash
# Escenario ampliado · exportación para la web (el escenario base usa 3d/export.sh y no se toca)
#   public/models/alaris-ward.glb             (modificadores aplicados, Draco, meta < 3 MB)
#   src/assets/renders/gas-network-ward.webp  (póster de la tarjeta, desde 3d/ward/card.png)
set -euo pipefail
cd "$(dirname "$0")/../.."
source 3d/blender_path.sh

"$BLENDER" -b --factory-startup -P 3d/ward/build_ward.py -- --stage D --export public/models/alaris-ward.glb

if [[ -f 3d/ward/card.png ]]; then
  "$BLENDER" -b --factory-startup -P 3d/ward/build_ward.py -- --poster 3d/ward/card.png src/assets/renders/gas-network-ward.webp
else
  echo "Falta 3d/ward/card.png: ejecuta 'bash 3d/ward/render_preview.sh card' y vuelve a exportar." >&2
fi

ls -la public/models/alaris-ward.glb src/assets/renders/gas-network-ward.webp 2>/dev/null || true
