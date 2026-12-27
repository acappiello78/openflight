#!/usr/bin/env bash
# Porta il Pi al ramo sperimentale (self-trigger + misure). Il firmware si aggiorna a parte.
set -euo pipefail
REPO="${OPENFLIGHT_DIR:-$HOME/openflight}"
FORK="${OPENFLIGHT_FORK:-https://github.com/acappiello78/openflight.git}"
SALVA="$HOME/openflight-prima-del-sperimentale"
cd "$REPO"
if pgrep -f openflight-server >/dev/null; then
    echo "OpenFlight è aperto: chiudilo e rilancia questo comando."; exit 1
fi
git config core.fileMode false
if [[ "$(git branch --show-current)" == sperimentale ]]; then
    git fetch "$FORK" prova/self-trigger-misure
    git merge --ff-only FETCH_HEAD
else
    # La correzione del replay è già dentro il ramo nuovo; altre modifiche fermano tutto.
    altre="$(git status --porcelain --untracked-files=no | awk '{print $2}' | grep -vx src/openflight/camera/replay.py || true)"
    if [[ -n "$altre" ]]; then
        echo "Ci sono modifiche locali che non conosco, non tocco niente:"; echo "$altre"; exit 1
    fi
    git fetch "$FORK" prova/self-trigger-misure
    mkdir -p "$SALVA"
    { git branch --show-current; git rev-parse HEAD; } >"$SALVA/versione.txt"
    git diff >"$SALVA/modifiche.patch"
    for f in run-openflight.sh run-openflight-prova.sh; do
        if [[ -f "$HOME/$f" ]]; then cp -pL "$HOME/$f" "$SALVA/$f"; fi
    done
    git checkout -- src/openflight/camera/replay.py
    git checkout -B sperimentale FETCH_HEAD
fi
(cd ui && npm ci && npm run build)
cp scripts/prova/scegli_scatto.py "$HOME/scegli_scatto.py"
# L'icona del desktop apre run-openflight-prova.sh: cambia solo il contenuto.
install -m 755 scripts/prova/run-openflight-sperimentale.sh "$HOME/run-openflight-prova.sh"
echo "FATTO: ramo sperimentale $(git rev-parse --short HEAD)"
