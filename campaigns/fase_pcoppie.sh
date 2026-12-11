#!/bin/bash
# fase_pcoppie.sh — matrice dei rallentamenti con il polling, strumento v2 (~7.5 h, stesso script sui due nodi).
# Configurazione polling: XRT di default (nessun xrt.ini), kds_interrupt=ert su entrambe le schede.
# Per ogni coppia (v sulle CPU, u sulla FPGA) le CPU elaborano poche unita' di v mentre la FPGA
# elabora abbastanza unita' di u da restare occupata per tutta la fase CPU (margine 1.3 sui
# rallentamenti attesi piu' 30 s); due ripetizioni per nodo, in ordine diretto e inverso.
# Riferimenti: ogni workload da solo sulle CPU (FPGA ferma) all'inizio, a meta' e alla fine.
# Rallentamento = tempo per unita' sulle CPU durante la sovrapposizione / tempo per unita' di riferimento.
#
# Uso:
#   ~/fase_pcoppie.sh --check
#   pagsh -c 'aklog && setsid nohup ~/fase_pcoppie.sh > /tmp/pcoppie_$(date +%m%d_%H%M).log 2>&1 < /dev/null &'

set -u
BASE=${BASE:-$HOME/energy_comparisons}
PAUSA=${PAUSA:-120}
IDLE=${IDLE:-300}
STAMP=$(date +%m%d_%H%M)
NODE=$(hostname -s)
FPGA_BDF=${FPGA_BDF:-0000:33:00.1}
FPGA_BDF2=${FPGA_BDF2:-0000:cc:00.1}
OUT=$BASE/work/raw/pcoppie_${NODE}_$STAMP
PLOG=/tmp/pcoppie_power_$STAMP.log
PERR=/tmp/pcoppie_power_err_$STAMP.log
INI=/tmp/pcoppie_xrt_$STAMP.ini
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
    local fw; fw=$(ventole_w)
    if [[ -z $fw ]]; then say "ATTENZIONE: sensore Sys Fan Pwr non leggibile"
    elif (( fw > FAN_MAX )); then say "ERRORE: ventole a $fw W (> $FAN_MAX W): velocita' non fissa?"; ok=0
    else say "ventole: $fw W (limite $FAN_MAX W)"; fi
    return $(( ok == 1 ? 0 : 1 ))
}

COPPIE="p_qpC_qpF QP:8 QP:12
p_qpC_nbF QP:0,NB:17 QP:1,NB:17
p_qpC_deF QP:0,DE:7 QP:4,DE:7
p_qpC_imF QP:0,IM:7 QP:4,IM:7
p_nbC_qpF NB:0,QP:12 NB:4,QP:12
p_nbC_nbF NB:15 NB:19
p_nbC_deF NB:0,DE:9 NB:4,DE:9
p_nbC_imF NB:0,IM:9 NB:4,IM:9
p_deC_qpF DE:0,QP:9 DE:6,QP:9
p_deC_nbF DE:0,NB:13 DE:6,NB:13
p_deC_deF DE:7 DE:13
p_deC_imF DE:0,IM:7 DE:6,IM:7
p_imC_qpF IM:0,QP:9 IM:12,QP:9
p_imC_nbF IM:0,NB:13 IM:12,NB:13
p_imC_deF IM:0,DE:8 IM:12,DE:8
p_imC_imF IM:7 IM:19"
riferimenti () {   # riferimenti <suffisso>: ogni workload da solo sulle CPU, FPGA ferma
    echo "r_qp_$1 QP:0 QP:4 1"; echo "r_nb_$1 NB:0 NB:4 1"
    echo "r_de_$1 DE:0 DE:6 1"; echo "r_im_$1 IM:0 IM:12 1"
}
sequenza () {
    riferimenti 1
    echo "$COPPIE" | awk '{print $1"_1", $2, $3, 1}'
    echo "IDLE meta"
    riferimenti 2
    echo "$COPPIE" | tac | awk '{print $1"_2", $2, $3, 1}'
    riferimenti 3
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
unset XRT_INI_PATH                                   # polling: configurazione di default di XRT
for d in . "$BASE" "$BASE/bin"; do              # cartella corrente, cartella dei run (cd $BASE), cartella degli script
    [[ -f $d/xrt.ini || -f $d/sdaccel.ini ]] && { say "ERRORE: xrt.ini o sdaccel.ini in $d: va rimosso per il polling"; exit 1; }; done
[[ -n ${SDACCEL_INI_PATH:-} ]] && { say "ERRORE: SDACCEL_INI_PATH impostata"; exit 1; }
say "polling: nessun xrt.ini (configurazione di default); Interrupt mode (kds_stat): $(kds)"
echo -e "epoch\tcpu_line" > "$OUT/procstat.tsv"
( while true; do echo -e "$(date +%s.%N)\t$(head -1 /proc/stat)" >> "$OUT/procstat.tsv"; sleep 5; done ) < /dev/null &
SPID=$!
say "registratore /proc/stat: PID $SPID -> $OUT/procstat.tsv"
{   echo "# pcoppie $STAMP  nodo $NODE  strumento v2, runtime con polling: XRT di default, kds_interrupt=ert su $FPGA_BDF e $FPGA_BDF2"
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
        *) run "$tag" "$alloc" "$units" "$m" ;;
    esac
done < <(sequenza)

R=$(wc -l < "$OUT/runs.tsv" 2>/dev/null || echo 0)
say "runs.tsv: $R run (attese 44)"
cp "$PLOG" "$OUT/" && say "log di potenza copiato in $OUT"
kill "$LPID" 2>/dev/null && say "logger fermato"
kill "$VPID" 2>/dev/null && say "registratore ventole fermato"
kill "$SPID" 2>/dev/null && say "registratore /proc/stat fermato"
awk -F'\t' 'NR > 1 && $2 != "" {n++; if (mn == "" || $2 < mn) mn = $2; if ($2 > mx) mx = $2} END {printf "ventole durante la campagna: %d letture, %s-%s W\n", n, mn, mx}' "$OUT/ventole.tsv"
say "analisi: python3 $BASE/bin/analyze_power.py $OUT/$(basename "$PLOG") $OUT/runs.tsv --csv $OUT/risultati.csv"
say "=== FINE ==="
