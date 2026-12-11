#!/bin/bash
# fase_cu2.sh (= fase_cu.sh con ORDINE) — verifica con il runtime XRT senza impronta, su cresco8-fpga1 (~14 h).
# Configurazione: xrt.ini [Runtime] ert=false (impostato dallo script con XRT_INI_PATH)
# e kds_interrupt = cu sulla scheda usata (impostato da root, verificato dallo script).
# Con questa configurazione i thread del driver dormono in attesa dell'interrupt
# (prove del 23/11: impronta 0 per DE e NB, makespan invariati).
#
# Fase 1, impronta (~15 min): QP, DE, NB, IM solo su FPGA, 3 unita' ciascuno.
#   Un registratore salva /proc/stat ogni 5 s (procstat.tsv): dai campioni nella
#   finestra di ogni run si ricavano i core occupati (utente e sistema).
# Fase 2, allocazioni a lavoro fissato (~13 h): le 12 coppie "A30 + B21" una volta,
#   l'ottimo senza interferenza (20,30,0,0) e l'ottimo con impronta (30,25,0,0)
#   due volte ciascuno.
#
# Previsioni (P_idle 714.8 W, t_cfg 5.9 s), T in s, E in kJ:
#   modello senza interferenza (atteso ora)       | con la matrice di interferenza (campagne)
#   ottimo (20,30,0,0)  2251 s  2324 kJ           |  2710 kJ
#   (30,25,0,0)         2480 s  2431 kJ           |  2458 kJ
#   NB30+QP21 2296 2345 | QP30+NB21 2302 2350 | QP30+DE21 2629 2652 | DE30+QP21 2764 2778
#   NB30+DE21 2610 2637 | DE30+NB21 2750 2766 | QP30+IM21 2968 2937 | NB30+IM21 2952 2924
#   IM30+QP21 3298 3220 | IM30+NB21 3287 3211 | DE30+IM21 3496 3411 | IM30+DE21 3667 3552
#
# Uso:
#   ./fase_cu2.sh --check
#   pagsh -c 'aklog && setsid nohup ~/fase_cu2.sh > /tmp/cu_$(date +%m%d_%H%M).log 2>&1 < /dev/null &'
# Sul secondo nodo, con le allocazioni in ordine inverso (le run interrotte al mattino
# sono allora le ultime coppie, gia' misurate sul primo nodo):
#   pagsh -c 'aklog && ORDINE=inverso setsid nohup ~/fase_cu2.sh > /tmp/cu_$(date +%m%d_%H%M).log 2>&1 < /dev/null &'
# Variabili: ORDINE (inverso), FPGA_BDF (default 0000:33:00.1, la scheda di --fpga-devices 0), PAUSA, IDLE, FAN_MAX.

set -u
BASE=${BASE:-$HOME/energy_comparisons}
PAUSA=${PAUSA:-120}
IDLE=${IDLE:-300}
STAMP=$(date +%m%d_%H%M)
NODE=$(hostname -s)
FPGA_BDF=${FPGA_BDF:-0000:33:00.1}
OUT=$BASE/work/raw/cu_${NODE}_$STAMP
PLOG=/tmp/cu_power_$STAMP.log
PERR=/tmp/cu_power_err_$STAMP.log
INI=/tmp/cu_xrt_$STAMP.ini
RM=bin/run_multi_pin.py
CFG=bin/workloads_qp8.json

# Governor: profilo tuned "hpc-compute" (performance) all'inizio, "cresco8" alla fine,
# anche in caso di errore o interruzione (trap); SETTLE: attesa dopo il cambio.
TUNED=${TUNED:-/usr/sbin/tuned-adm}
PROF_MISURA=${PROF_MISURA:-hpc-compute}
PROF_FINE=${PROF_FINE:-cresco8}
SETTLE=${SETTLE:-600}
FAN_MAX=${FAN_MAX:-250}
ventole_w () { sudo -n ipmitool sdr 2>/dev/null | awk -F'|' '/Sys Fan Pwr/ {gsub(/[^0-9]/,"",$2); print $2; exit}'; }
ventole_riga () {   # epoch, W ventole, RPM min, RPM max, aria in ingresso (C)
    local sdr; sdr=$(sudo -n ipmitool sdr 2>/dev/null)
    echo "$sdr" | awk -F'|' -v t="$(date +%s)" '
        /Sys Fan Pwr/            {gsub(/[^0-9]/,"",$2); w=$2}
        /Fan .*Tach/             {gsub(/[^0-9]/,"",$2); r=$2+0; if (mn==""||r<mn) mn=r; if (r>mx) mx=r}
        /Ambient Temp|Inlet Temp/ {gsub(/[^0-9]/,"",$2); if (a=="") a=$2}
        END {printf "%s\t%s\t%s\t%s\t%s\n", t, w, mn, mx, a}'
}
say () { echo "[$(date +%H:%M:%S)] $*"; }
check () {
    local ok=1 gov
    gov=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)
    say "nodo: $NODE   governor: $gov   XRT: $(xrt-smi --version 2>/dev/null | grep -m1 -i version | tr -s ' ')"
    [[ $NODE == cresco8-fpga[12] ]] || { say "ERRORE: va lanciato su un nodo N48"; ok=0; }
    if [[ $gov != performance ]]; then
        if sudo -n -l $TUNED >/dev/null 2>&1; then
            say "governor $gov: lo script attivera' il profilo $PROF_MISURA e alla fine $PROF_FINE"
        else
            say "ERRORE: governor $gov e nessun permesso sudo per cambiarlo"; ok=0
        fi
    fi
    grep -q -- "--fpga-devices" "$BASE/$RM" || { say "ERRORE: $RM senza --fpga-devices"; ok=0; }
    grep -q -- "--main-cores" "$BASE/$CFG" 2>/dev/null || { say "ERRORE: $CFG mancante o senza --main-cores"; ok=0; }
    if pgrep -u "$USER" -f "run_multi|power_logger.py|\.xclbin" > /dev/null; then
        say "ERRORE: processi gia' attivi"; ok=0; fi
    tokens 2>/dev/null | grep -i "tokens for" || say "ATTENZIONE: nessun token"
    local km; km=$(cat /sys/bus/pci/devices/$FPGA_BDF/kds_interrupt 2>/dev/null)
    if [[ $km != cu ]]; then say "ERRORE: kds_interrupt di $FPGA_BDF = '$km' (serve 'cu': echo cu > /sys/bus/pci/devices/$FPGA_BDF/kds_interrupt, da root)"; ok=0
    else say "kds_interrupt di $FPGA_BDF: cu"; fi
    local fw; fw=$(ventole_w)
    if [[ -z $fw ]]; then say "ATTENZIONE: sensore Sys Fan Pwr non leggibile"
    elif (( fw > FAN_MAX )); then say "ERRORE: ventole a $fw W (> $FAN_MAX W): velocita' non fissa?"; ok=0
    else say "ventole: $fw W (limite $FAN_MAX W)"; fi
    return $(( ok == 1 ? 0 : 1 ))
}

U="QP:30,NB:30,DE:30,IM:30"
OPTN="QP:20,NB:30,DE:0,IM:0"
OPTO="QP:30,NB:25,DE:0,IM:0"
# sequenza: <tag> <alloc> [units] oppure "IDLE <nome>"
sequenza () {
    if [[ ${ORDINE:-} == inverso ]]; then   # impronta prima, poi le allocazioni in ordine inverso
        sequenza_diretta | head -5; sequenza_diretta | tail -n +6 | grep -v "^IDLE finale" | tac | grep -v "^IDLE meta"
        echo "IDLE finale"; return; fi
    sequenza_diretta
}
sequenza_diretta () {
    echo "fp_QP QP:3 QP:3"; echo "fp_DE DE:3 DE:3"; echo "fp_NB NB:3 NB:3"; echo "fp_IM IM:3 IM:3"
    echo "IDLE dopo_impronta"
    echo "optn_1 $OPTN"
    echo "nb30de21 QP:0,NB:30,DE:21,IM:0";  echo "qp30de21 QP:30,NB:0,DE:21,IM:0"
    echo "de30nb21 QP:0,NB:21,DE:30,IM:0";  echo "de30qp21 QP:21,NB:0,DE:30,IM:0"
    echo "nb30qp21 QP:21,NB:30,DE:0,IM:0";  echo "qp30nb21 QP:30,NB:21,DE:0,IM:0"
    echo "opto_1 $OPTO"
    echo "IDLE meta"
    echo "nb30im21 QP:0,NB:30,DE:0,IM:21";  echo "qp30im21 QP:30,NB:0,DE:0,IM:21"
    echo "im30nb21 QP:0,NB:21,DE:0,IM:30";  echo "im30qp21 QP:21,NB:0,DE:0,IM:30"
    echo "de30im21 QP:0,NB:0,DE:30,IM:21";  echo "im30de21 QP:0,NB:0,DE:21,IM:30"
    echo "opto_2 $OPTO"
    echo "optn_2 $OPTN"
    echo "IDLE finale"
}

if [[ ${1:-} == --check ]]; then check; exit $?; fi
check || { say "controlli falliti"; exit 1; }

profilo () {   # profilo <tuned> <governor atteso>: attiva e verifica su tutti i core
    sudo -n $TUNED profile "$1" >/dev/null 2>&1
    sleep 5
    local n; n=$(grep -c -v "^$2$" /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | awk -F: '{s+=$2} END {print s}')
    (( n == 0 )) && say "profilo $1 attivo: governor $2 su tutti i core" || say "ATTENZIONE: profilo $1, $n core non in $2"
    return $(( n == 0 ? 0 : 1 ))
}
GOV_INIZIO=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)
ripristino () {
    [[ -n ${LPID:-} ]] && kill "$LPID" 2>/dev/null
    [[ -n ${VPID:-} ]] && kill "$VPID" 2>/dev/null
    [[ -n ${SPID:-} ]] && kill "$SPID" 2>/dev/null
    profilo "$PROF_FINE" schedutil || true
}
trap ripristino EXIT
trap 'exit 1' INT TERM HUP
if ! PYTHONUNBUFFERED=1 $TUNED active 2>/dev/null | grep -q "$PROF_MISURA"; then
    profilo "$PROF_MISURA" performance || { say "ERRORE: impossibile attivare $PROF_MISURA"; exit 1; }
    if [[ $GOV_INIZIO != performance ]]; then
        say "attesa di stabilizzazione: $SETTLE s"; sleep "$SETTLE"
    fi
fi

mkdir -p "$OUT"
setsid nohup taskset -c 47 python3 "$BASE/bin/power_logger.py" --inband --no-fpga \
    > "$PLOG" 2> "$PERR" < /dev/null &
sleep 60
N=$(wc -l < "$PLOG")
if (( N < 40 )) || grep -qiE "error|traceback|denied" "$PERR"; then
    say "ERRORE: logger non attivo ($N righe in 60 s)"; cat "$PERR"; exit 1; fi
LPID=$(pgrep -u "$USER" -f power_logger.py | head -1)
say "logger ok: $N righe, PID $LPID"
echo -e "epoch\tventole_W\trpm_min\trpm_max\taria_C" > "$OUT/ventole.tsv"
( while true; do ventole_riga >> "$OUT/ventole.tsv"; sleep 60; done ) < /dev/null &
VPID=$!
say "registratore ventole: PID $VPID -> $OUT/ventole.tsv"
printf "[Runtime]\nert=false\n" > "$INI"; cp "$INI" "$OUT/xrt.ini"
export XRT_INI_PATH=$INI
say "xrt.ini: ert=false (XRT_INI_PATH=$INI); kds_interrupt di $FPGA_BDF: $(cat /sys/bus/pci/devices/$FPGA_BDF/kds_interrupt)"
echo -e "epoch\tcpu_line" > "$OUT/procstat.tsv"
( while true; do echo -e "$(date +%s.%N)\t$(head -1 /proc/stat)" >> "$OUT/procstat.tsv"; sleep 5; done ) < /dev/null &
SPID=$!
say "registratore /proc/stat: PID $SPID -> $OUT/procstat.tsv"
{   echo "# cu $STAMP  ordine ${ORDINE:-diretto}  nodo $NODE  runtime senza impronta: xrt.ini ert=false, kds_interrupt=cu su $FPGA_BDF"
    echo "# governor $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor) (iniziale $GOV_INIZIO, ripristino con il profilo $PROF_FINE)"
    echo "# tuned $(PYTHONUNBUFFERED=1 $TUNED active 2>/dev/null | grep -m1 -i profile)"
    echo "# xrt $(xrt-smi --version 2>/dev/null | grep -m1 -i version | tr -s ' ')"
    echo "# kernel $(uname -r)"
    echo "# avvio $(uptime -s)"
    echo "# log potenza $PLOG"
} > "$OUT/info.txt"
echo -e "finestra\tt0\tt1" > "$OUT/idle_windows.tsv"
idle () { local t0; t0=$(date +%s.%N); say "idle $1: $IDLE s"; sleep "$IDLE"
          echo -e "$1\t$t0\t$(date +%s.%N)" >> "$OUT/idle_windows.tsv"; }
run () {   # run <tag> <alloc> [units]: core condivisi, nessun pinning, una scheda
    local units=${3:-$U}
    say "=== $1  alloc $2  units $units  (ventole $(ventole_w) W, kds $(cat /sys/bus/pci/devices/$FPGA_BDF/kds_interrupt))"
    ( cd "$BASE" && python3 $RM --config "$CFG" --units "$units" --alloc "$2" --fpga-devices 0 \
                     --run --tag "$1" --outdir "$OUT" ) > "$OUT/$1.out" 2>&1 < /dev/null
    (( $? != 0 )) && say "ERRORE: $1"
    grep -E "MAKESPAN|Traceback" "$OUT/$1.out" | head -2
    sleep "$PAUSA"
}

idle iniziale
while read -r tag alloc units; do
    if [[ $tag == IDLE ]]; then idle "$alloc"; else run "$tag" "$alloc" "$units"; fi
done < <(sequenza)

R=$(wc -l < "$OUT/runs.tsv" 2>/dev/null || echo 0)
say "runs.tsv: $R run (attese 20)"
cp "$PLOG" "$OUT/" && say "log di potenza copiato in $OUT"
kill "$LPID" 2>/dev/null && say "logger fermato"
kill "$VPID" 2>/dev/null && say "registratore ventole fermato"
kill "$SPID" 2>/dev/null && say "registratore /proc/stat fermato"
awk -F'\t' 'NR > 1 && $2 != "" {n++; if (mn == "" || $2 < mn) mn = $2; if ($2 > mx) mx = $2} END {printf "ventole durante la campagna: %d letture, %s-%s W\n", n, mn, mx}' "$OUT/ventole.tsv"
say "analisi: python3 $BASE/bin/analyze_power.py $OUT/$(basename "$PLOG") $OUT/runs.tsv --csv $OUT/risultati.csv"
say "=== FINE ==="
