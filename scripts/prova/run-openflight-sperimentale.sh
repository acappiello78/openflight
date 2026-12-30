#!/usr/bin/env bash
# OpenFlight launcher del ramo SPERIMENTALE (27 dic 2026): self-trigger + misure.
# Le misure della postazione le chiede il kiosk all'avvio: niente ~/misure_campo.py.
# Altezze di antenna e camera fisse, misurate dal piano su cui poggia l'unità.
openflight_installed_dir="$HOME/openflight"

set -o pipefail

project_dir="${OPENFLIGHT_DIR:-$openflight_installed_dir}"
runtime_dir="${XDG_RUNTIME_DIR:-/tmp}"
log_dir="${OPENFLIGHT_LOG_DIR:-$HOME/openflight_sessions/terminal_logs}"
lock_file="$runtime_dir/openflight-launch.lock"

mkdir -p "$runtime_dir" "$log_dir"
exec 9>"$lock_file"
if ! flock -n 9; then
    exit 0
fi

if ! cd "$project_dir"; then
    logger -t openflight "OpenFlight project directory not found: $project_dir"
    exit 1
fi

openflight_args=(
    --startup-splash
    --ballistics
    --calculated-spin

    # Salva i dati grezzi IWR per l'analisi a casa (~0,7 MB a colpo, 17 dic)
    --debug

    # OPS243 sulla UART del Pi
    --radar-port /dev/ttyAMA0

    # IWR6843. Tee, rete, palla e tappetino si correggono sullo schermo.
    --iwr6843
    --iwr6843-tilt-deg 10.0
    --iwr6843-radar-height-m 0.054
    # Misure di partenza sullo schermo: palla a 180 cm dal bordo del fronte radar
    # (centro della fascia 1,7-2,0 m consigliata per il radar), sul tappetino
    # senza tee, campo aperto ("No net"). Tappetino a livello dell'unità.
    # Qui i valori partono dalla faccia del radar: il programma aggiunge 27 mm.
    --iwr6843-tee-m 1.829
    --iwr6843-net-m 45.008
    --iwr6843-ball-height-m 0.021
    # Angolo di lancio calcolato sul Pi, come prima; il firmware riempie i vuoti
    --iwr6843-host-angles

    # Inclinometro LIS3DH
    --inclinometer
    --inclinometer-zero-offset 1.539

    # Camera OV9281 (montata dritta: niente rotate-180)
    --camera-capture
    --camera-shot-analysis
    --camera-flight-launch
    --camera-capture-width 320
    --camera-capture-height 200
    --camera-capture-fps 450
    --camera-capture-pre-ms 150
    --camera-capture-post-ms 50
    --camera-capture-mount-height-m 0.093

    # UPS: da attivare quando il fuel gauge 0x36 risponde
    # --battery geekworm
)

# Finestra di scelta. Se non si apre, parte SUONO, come prima.
scelta="$(DISPLAY="${DISPLAY:-:0}" /usr/bin/python3 "$HOME/scegli_scatto.py")" || scelta=suono
[[ "$scelta" == annulla ]] && exit 0
if [[ "$scelta" == radar ]]; then
    # Scatta il radar TI (firmware 1.0.7). Il filo GATE va staccato dall'OPS243.
    # Soglia 6: con quella predefinita (1) il 28 dic scattava sul rumore, anche a scena vuota.
    openflight_args+=(--iwr6843-self-trigger --iwr6843-self-trigger-snr 6)
    # Scrive nel log perché ogni swing è stato scartato.
    openflight_args+=(--iwr6843-log-near-misses)
else
    scelta=suono
    # Il profilo usato il 23 dicembre.
    openflight_args+=(--iwr6843-config config/iwr6843_l3dump_wide_24f3ms_53bin_iq16.cfg)
fi

log_file="$log_dir/kiosk_$(date +%Y%m%d_%H%M%S).log"
echo "Scatto scelto: $scelta" >>"$log_file"
scripts/start-kiosk.sh "${openflight_args[@]}" 2>&1 | tee -a "$log_file"
status=${PIPESTATUS[0]}

if (( status != 0 )); then
    logger -t openflight "OpenFlight exited with status $status; see $log_file"
fi
exit "$status"
