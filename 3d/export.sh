#!/usr/bin/env bash
# E · Exportación para la web
#   public/models/alaris-room.glb           (modificadores aplicados, Draco, meta < 3 MB)
#   src/assets/renders/gas-network-3d.webp  (póster/fallback de la tarjeta "Diseño de redes de gases",
#                                            desde 3d/card.png; ejecuta antes `render_preview.sh card`)
# La iluminación de Blender NO se exporta: se recrea en src/components/ui/PipelinesViewer.astro (Three.js).
set -euo pipefail
cd "$(dirname "$0")/.."
source 3d/blender_path.sh

"$BLENDER" -b --factory-startup -P 3d/build_scene.py -- --stage D --export public/models/alaris-room.glb

if [[ -f 3d/card.png ]]; then
  "$BLENDER" -b --factory-startup -P 3d/build_scene.py -- --poster 3d/card.png src/assets/renders/gas-network-3d.webp
else
  echo "Falta 3d/card.png: ejecuta 'bash 3d/render_preview.sh card' y vuelve a exportar." >&2
fi

ls -la public/models/alaris-room.glb src/assets/renders/gas-network-3d.webp 2>/dev/null || true
