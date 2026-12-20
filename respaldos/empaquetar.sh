#!/bin/sh
# Crea respaldos/lambda.zip con pg_dump 18. Uso: sh respaldos/empaquetar.sh
set -e
cd "$(dirname "$0")"
docker run --rm -v "$PWD":/src -e DUENO="$(id -u):$(id -g)" amazonlinux:2023 sh -ec '
  dnf -q -y install postgresql18 zip findutils >/dev/null 2>&1
  mkdir -p /p/pg/bin /p/pg/lib
  for b in pg_dump pg_restore; do
    cp -L "$(command -v $b)" /p/pg/bin/
    # glibc la pone Lambda; el resto de las librerías viaja en el paquete
    ldd "$(command -v $b)" | awk "/=> \//{print \$3}" | grep -vE "/(libc|libm|libdl|libpthread|librt|libresolv)\.so" | xargs -I{} cp -Ln {} /p/pg/lib/
  done
  cp /src/handler.py /p/; chmod -R a+rX /p; cd /p; rm -f /src/lambda.zip; zip -qr /src/lambda.zip .; chown $DUENO /src/lambda.zip'
ls -lh lambda.zip
