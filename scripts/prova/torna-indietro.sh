#!/usr/bin/env bash
# Rimette la versione usata prima del ramo sperimentale.
set -euo pipefail
REPO="${OPENFLIGHT_DIR:-$HOME/openflight}"
SALVA="$HOME/openflight-prima-del-sperimentale"
cd "$REPO"
if pgrep -f openflight-server >/dev/null; then
    echo "OpenFlight è aperto: chiudilo e rilancia questo comando."; exit 1
fi
{ read -r ramo; read -r commit; } <"$SALVA/versione.txt"
git checkout "${ramo:-$commit}"
if [[ -s "$SALVA/modifiche.patch" ]]; then git apply "$SALVA/modifiche.patch"; fi
(cd ui && npm ci && npm run build)
for f in run-openflight.sh run-openflight-prova.sh; do
    if [[ -f "$SALVA/$f" ]]; then cp -p "$SALVA/$f" "$HOME/$f"; fi
done
echo "FATTO: tornato a $(git rev-parse --short HEAD)"
echo "Se avevi caricato il firmware 1.0.6 o 1.0.7, va ricaricato anche quello vecchio."
