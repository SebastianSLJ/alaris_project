#!/usr/bin/env bash
# Localiza el ejecutable de Blender (Windows / macOS / Linux). Se puede forzar con BLENDER=/ruta/blender.
if [[ -z "${BLENDER:-}" ]]; then
  for c in \
    "/f/Blender/blender.exe" "F:/Blender/blender.exe" \
    "/c/Program Files/Blender Foundation/"Blender*/blender.exe \
    "/Applications/Blender.app/Contents/MacOS/Blender" \
    "$(command -v blender 2>/dev/null || true)"; do
    if [[ -n "$c" && -x "$c" ]]; then BLENDER="$c"; break; fi
  done
fi
if [[ -z "${BLENDER:-}" ]]; then
  echo "No se encontró Blender. Define BLENDER=/ruta/al/ejecutable" >&2
  exit 1
fi
export BLENDER
"$BLENDER" --version | head -1
