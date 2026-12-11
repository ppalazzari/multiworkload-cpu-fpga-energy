#!/bin/bash
# fase_pval.sh — validazione con il polling, strumento v2 (~23 h per nodo, PARTE=A su fpga1, B su fpga2).
# Configurazione polling: XRT di default (nessun xrt.ini), kds_interrupt=ert su entrambe le schede.
#   ottimo con interferenza (OPTP, previsto (25,30,0,0)) due volte; ottimo senza interferenza
#   (20,30,0,0) e (30,25,0,0); le 12 coppie a lavoro fissato; N_w = 10: ottimo (OPT10P) e
#   15 casuali; giustapposta (17,17,12,7). Solo una scheda.
#
# Uso:
#   PARTE=A ~/fase_pval.sh --check
#   pagsh -c 'aklog && PARTE=A setsid nohup ~/fase_pval.sh > /tmp/pval_$(date +%m%d_%H%M).log 2>&1 < /dev/null &'
# In coda a fase_pcal.sh (lanciato subito dopo di essa, sullo stesso nodo):
#   pagsh -c 'aklog && PARTE=A setsid nohup ~/fase_pval.sh --attendi > /tmp/pval_$(date +%m%d_%H%M).log 2>&1 < /dev/null &'

set -u
BASE=${BASE:-$HOME/energy_comparisons}
PAUSA=${PAUSA:-120}
IDLE=${IDLE:-300}
PARTE=${PARTE:?imposta PARTE=A oppure PARTE=B}
STAMP=$(date +%m%d_%H%M)
NODE=$(hostname -s)
FPGA_BDF=${FPGA_BDF:-0000:33:00.1}
FPGA_BDF2=${FPGA_BDF2:-0000:cc:00.1}
OUT=$BASE/work/raw/pval${PARTE}_${NODE}_$STAMP
PLOG=/tmp/pval_power_$STAMP.log
PERR=/tmp/pval_power_err_$STAMP.log
INI=/tmp/pval_xrt_$STAMP.ini
RM=bin/run_multi_pin2.py      # v2: ogni workload si avvia dentro la run
CFG=bin/workloads_qp8_2.json  # v2: wrapper multi-istanza con chiusura in parallelo
CFG2=bin/workloads_pin_2.json # due schede, stesso wrapper v2
ORDER=QP,NB,DE,IM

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
# modalita' reale: kds_interrupt in lettura risponde sempre 'cu' dopo una scrittura (difetto di xocl_sysfs.c),
# lo stato vero e' in kds_stat ("Interrupt mode: ...")
modo () { sed -n 's/^Interrupt mode: //p' /sys/bus/pci/devices/$1/kds_stat 2>/dev/null; }
kds () { echo "$(modo $FPGA_BDF)/$(modo $FPGA_BDF2)"; }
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
    # configurazioni v2: copie di quelle usate finora, con il wrapper v2
    local c
    for c in workloads_qp8 workloads_pin; do
        if [[ ! -f $BASE/bin/${c}_2.json ]]; then
            sed 's#multi_instance_worker_pin\.py#multi_instance_worker_pin2.py#g' "$BASE/bin/$c.json" > "$BASE/bin/${c}_2.json"
            say "creato bin/${c}_2.json"; fi
        grep -q multi_instance_worker_pin2.py "$BASE/bin/${c}_2.json" || { say "ERRORE: bin/${c}_2.json non usa il wrapper v2"; ok=0; }
    done
    grep -q -- "--main-cores" "$BASE/$CFG" 2>/dev/null || { say "ERRORE: $CFG mancante o senza --main-cores"; ok=0; }
    if pgrep -u "$USER" -f "run_multi|power_logger.py|\.xclbin" > /dev/null; then
        say "ERRORE: processi gia' attivi"; ok=0; fi
    tokens 2>/dev/null | grep -i "tokens for" || say "ATTENZIONE: nessun token"
    local b km
    for b in $FPGA_BDF $FPGA_BDF2; do
        km=$(modo $b)
        if [[ $km != ert ]]; then say "ERRORE: Interrupt mode di $b = '$km' in kds_stat (il polling richiede 'ert': echo ert | sudo tee /sys/bus/pci/devices/$b/kds_interrupt)"; ok=0
        else say "Interrupt mode di $b: ert (polling)"; fi
    done
    for f in bin/run_multi_pin2.py bin/multi_instance_worker_pin2.py; do
        [[ -x $BASE/$f ]] || { say "ERRORE: manca $f o non e' eseguibile (chmod +x)"; ok=0; }; done
    [[ $PARTE == [AB] ]] || { say "ERRORE: PARTE deve essere A o B"; ok=0; }
    local fw; fw=$(ventole_w)
    if [[ -z $fw ]]; then say "ATTENZIONE: sensore Sys Fan Pwr non leggibile"
    elif (( fw > FAN_MAX )); then say "ERRORE: ventole a $fw W (> $FAN_MAX W): velocita' non fissa?"; ok=0
    else say "ventole: $fw W (limite $FAN_MAX W)"; fi
    return $(( ok == 1 ? 0 : 1 ))
}

U="QP:30,NB:30,DE:30,IM:30"; U10="QP:10,NB:10,DE:10,IM:10"
CAS_A="c01 QP:8,NB:2,DE:9,IM:4
c02 QP:1,NB:1,DE:8,IM:7
c03 QP:0,NB:7,DE:2,IM:1
c04 QP:8,NB:6,DE:3,IM:0
c05 QP:2,NB:9,DE:8,IM:5
c06 QP:4,NB:1,DE:10,IM:0
c07 QP:3,NB:2,DE:3,IM:1
c08 QP:4,NB:5,DE:7,IM:2
c09 QP:6,NB:3,DE:6,IM:2
c10 QP:2,NB:0,DE:5,IM:6
c11 QP:8,NB:7,DE:0,IM:6
c12 QP:3,NB:10,DE:9,IM:3
c13 QP:10,NB:3,DE:4,IM:5
c14 QP:6,NB:2,DE:2,IM:10
c15 QP:4,NB:5,DE:0,IM:9"
CAS_B="c16 QP:1,NB:4,DE:9,IM:7
c17 QP:0,NB:10,DE:5,IM:8
c18 QP:5,NB:9,DE:7,IM:4
c19 QP:9,NB:2,DE:2,IM:3
c20 QP:7,NB:8,DE:6,IM:8
c21 QP:7,NB:6,DE:10,IM:3
c22 QP:9,NB:5,DE:1,IM:9
c23 QP:2,NB:4,DE:4,IM:0
c24 QP:5,NB:1,DE:3,IM:4
c25 QP:5,NB:7,DE:8,IM:9
c26 QP:6,NB:4,DE:4,IM:10
c27 QP:0,NB:10,DE:6,IM:6
c28 QP:9,NB:8,DE:9,IM:10
c29 QP:10,NB:0,DE:1,IM:2
c30 QP:10,NB:9,DE:0,IM:5"
[[ ${PARTE:-A} == B ]] && CAS=$CAS_B || CAS=$CAS_A
OPT2=${OPT2:-QP:30,NB:30,DE:6,IM:0}; OPT10=${OPT10:-QP:7,NB:10,DE:0,IM:0}
OPTN="QP:20,NB:30,DE:0,IM:0"; OPTO="QP:30,NB:25,DE:0,IM:0"; OPTP=${OPTP:-QP:25,NB:30,DE:0,IM:0}; OPT10P=${OPT10P:-QP:9,NB:10,DE:0,IM:0}; JX="QP:17,NB:17,DE:12,IM:7"
PAIRS="nb30qp21 QP:21,NB:30,DE:0,IM:0
qp30nb21 QP:30,NB:21,DE:0,IM:0
nb30de21 QP:0,NB:30,DE:21,IM:0
qp30de21 QP:30,NB:0,DE:21,IM:0
de30nb21 QP:0,NB:21,DE:30,IM:0
de30qp21 QP:21,NB:0,DE:30,IM:0
nb30im21 QP:0,NB:30,DE:0,IM:21
qp30im21 QP:30,NB:0,DE:0,IM:21
im30nb21 QP:0,NB:21,DE:0,IM:30
im30qp21 QP:21,NB:0,DE:0,IM:30
de30im21 QP:0,NB:0,DE:30,IM:21
im30de21 QP:0,NB:0,DE:21,IM:30"
[[ ${PARTE:-A} == B ]] && PAIRS=$(echo "$PAIRS" | tac)
# sequenza: <tag> <alloc> <units> <m>   oppure   "IDLE <nome>" / "VERIFICA"
sequenza () {
    echo "optp_1 $OPTP $U 1"
    echo "$PAIRS" | head -6 | awk -v u="$U" '{print $1, $2, u, 1}'
    echo "optn_1 $OPTN $U 1"
    echo "IDLE meta1"
    echo "opt10p_1 $OPT10P $U10 1"
    echo "$CAS" | head -8 | awk -v u="$U10" '{print $1, $2, u, 1}'
    echo "opto_1 $OPTO $U 1"
    echo "IDLE meta2"
    echo "$CAS" | tail -n +9 | awk -v u="$U10" '{print $1, $2, u, 1}'
    echo "$PAIRS" | tail -n +7 | awk -v u="$U" '{print $1, $2, u, 1}'
    echo "jx_1 $JX $U 1"
    echo "optp_2 $OPTP $U 1"
    echo "IDLE finale"
}

if [[ ${1:-} == --check ]]; then check; exit $?; fi
if [[ ${1:-} == --attendi ]]; then   # attesa passiva della fine di fase_pcal.sh
    say "attendo la fine di fase_pcal.sh (controllo ogni ${ATTESA:-300} s)"
    while pgrep -u "$USER" -f "bash .*fase_pcal\.sh" > /dev/null \
          || pgrep -u "$USER" -f "run_multi|power_logger.py" > /dev/null; do
        sleep "${ATTESA:-300}"
    done
    say "fase_pcal.sh terminata: attendo 2 minuti e parto"; sleep 120
    STAMP=$(date +%m%d_%H%M); OUT=$BASE/work/raw/pval${PARTE}_${NODE}_$STAMP
    PLOG=/tmp/pval_power_$STAMP.log; PERR=/tmp/pval_power_err_$STAMP.log; INI=/tmp/pval_xrt_$STAMP.ini
fi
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
unset XRT_INI_PATH                                   # polling: configurazione di default di XRT
for d in . "$BASE" "$BASE/bin"; do              # cartella corrente, cartella dei run (cd $BASE), cartella degli script
    [[ -f $d/xrt.ini || -f $d/sdaccel.ini ]] && { say "ERRORE: xrt.ini o sdaccel.ini in $d: va rimosso per il polling"; exit 1; }; done
[[ -n ${SDACCEL_INI_PATH:-} ]] && { say "ERRORE: SDACCEL_INI_PATH impostata"; exit 1; }
say "polling: nessun xrt.ini (configurazione di default); Interrupt mode (kds_stat): $(kds)"
echo -e "epoch\tcpu_line" > "$OUT/procstat.tsv"
( while true; do echo -e "$(date +%s.%N)\t$(head -1 /proc/stat)" >> "$OUT/procstat.tsv"; sleep 5; done ) < /dev/null &
SPID=$!
say "registratore /proc/stat: PID $SPID -> $OUT/procstat.tsv"
{   echo "# pval $STAMP  parte $PARTE  nodo $NODE  ottimi $OPTP | $OPT10P  strumento v2, runtime con polling: XRT di default, kds_interrupt=ert su $FPGA_BDF e $FPGA_BDF2"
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
pulizia () {
    pkill -u "$USER" -f "\.xclbin" 2>/dev/null
    pkill -u "$USER" -f multi_instance_worker 2>/dev/null
    pkill -u "$USER" -f "algo3_batch_omp|nbody_cpu|deflate_cpu|qp_dyn_quad" 2>/dev/null
    sleep 10
}
DUE=1   # 0 se la verifica delle due schede fallisce: le run con m = 2 vengono saltate
run () {   # run <tag> <alloc> <units> <m>: core condivisi, nessun pinning
    local cfg=$CFG dev=0
    if [[ $4 == 2 ]]; then
        (( DUE == 1 )) || { say "salto $1 (m = 2, verifica delle schede fallita)"; return; }
        cfg=$CFG2; dev=0,1
    fi
    say "=== $1  m $4  alloc $2  units $3  (ventole $(ventole_w) W, kds $(kds))"
    ( cd "$BASE" && python3 $RM --config "$cfg" --units "$3" --alloc "$2" --fpga-devices $dev --order $ORDER \
                     --run --tag "$1" --outdir "$OUT" ) > "$OUT/$1.out" 2>&1 < /dev/null
    local rc=$?
    grep -E "MAKESPAN|scheda [01]:|Traceback" "$OUT/$1.out" | head -3
    (( rc != 0 )) && { say "ERRORE: $1 terminata con codice $rc"; pulizia; }
    sleep "$PAUSA"
}
verifica () {   # verifica <tag> <W:4> <variabile> <tempo massimo per scheda, s>
    local tag=$1 u=$2 var=$3 tmax=$4 V="$OUT/$1.out"
    run "$tag" "$u" "$u" 2
    if grep -q "$var=0 -> device\[0\]" "$V" && grep -q "$var=1 -> device\[1\]" "$V" \
       && grep -q "MAKESPAN" "$V" && python3 - "$OUT/${tag}_timeline.json" "$tmax" <<'EOF2'
import json, sys
d = json.load(open(sys.argv[1]))["sequenze"]; tmax = float(sys.argv[2])
ok = all(k in d and d[k] and 0 < d[k][0]["calcolo_s"] < tmax for k in ("FPGA0", "FPGA1"))
print("  calcolo per scheda:", {k: round(d[k][0]["calcolo_s"], 1) for k in ("FPGA0", "FPGA1") if d.get(k)})
sys.exit(0 if ok else 1)
EOF2
    then say "verifica $tag ok"
    else say "ATTENZIONE: verifica $tag non passata: salto le run con due schede"; DUE=0; fi
}

idle iniziale
while read -r tag alloc units m; do
    case $tag in
        IDLE) idle "$alloc" ;;
        VERIFICA) verifica verifica_nb "NB:4" FPGA_DEVICE 120
                  (( DUE == 1 )) && verifica verifica_qp "QP:4" QP_DEVICE 120 ;;
        *) run "$tag" "$alloc" "$units" "$m" ;;
    esac
done < <(sequenza)

R=$(wc -l < "$OUT/runs.tsv" 2>/dev/null || echo 0)
say "runs.tsv: $R run (attese 35)"
cp "$PLOG" "$OUT/" && say "log di potenza copiato in $OUT"
kill "$LPID" 2>/dev/null && say "logger fermato"
kill "$VPID" 2>/dev/null && say "registratore ventole fermato"
kill "$SPID" 2>/dev/null && say "registratore /proc/stat fermato"
awk -F'\t' 'NR > 1 && $2 != "" {n++; if (mn == "" || $2 < mn) mn = $2; if ($2 > mx) mx = $2} END {printf "ventole durante la campagna: %d letture, %s-%s W\n", n, mn, mx}' "$OUT/ventole.tsv"
say "analisi: python3 $BASE/bin/analyze_power.py $OUT/$(basename "$PLOG") $OUT/runs.tsv --csv $OUT/risultati.csv"
say "=== FINE ==="
