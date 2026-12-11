"""CPU footprint of the FPGA runtime (Table 3): cores kept busy on average while only the
FPGA computes, in the two configurations of XRT.

polling    data/raw/footprint_polling: the kernel's busy CPU time (/proc/stat, sampled every
           second in stat_*.tsv) over the compute window of each fpga_* run, minus the mean
           of the idle windows; runs with 2 and 10 units, two each.
interrupt  data/raw/footprint_interrupt: /proc/stat sampled every 5 s (procstat.tsv) over each
           fp_* run (3 units of one workload on the FPGA), user and system time separately.

Usage: python3 analysis/footprint.py
"""
import glob
import os
import statistics as st

import numpy as np

from common import NAME, RAW, W, idle_windows, runs, sessions, timeline


def polling():
    out = {}
    for d in sessions("footprint_polling"):
        S = []
        for f in glob.glob(os.path.join(d, "stat_*.tsv")):
            for line in open(f):
                a, b = line.split(); S.append((float(a), float(b)))
        S.sort()

        def busy(t0, t1):
            s = [x for x in S if t0 <= x[0] <= t1]
            return (s[-1][1] - s[0][1]) / (s[-1][0] - s[0][0])

        base = st.mean(busy(a + 30, b) for _, a, b in idle_windows(d))
        for tag, _, _ in runs(d):
            if not tag.startswith("fpga_"):
                continue
            j = timeline(d, tag)
            seg = [s for v in j["sequenze"].values() for s in v][0]
            out.setdefault(NAME[seg["workload"]], []).append(busy(seg["t_start"], seg["t_end"]) - base)
    return out


def interrupt():
    out = {}
    for d in sessions("footprint_interrupt"):
        S = []
        for line in open(os.path.join(d, "procstat.tsv")).readlines()[1:]:
            t, rest = line.split("\t", 1)
            S.append([float(t)] + [int(x) for x in rest.split()[1:9]])
        S = np.array(S)
        ncpu = 48

        def cores(a, b):
            s = S[(S[:, 0] >= a + 5) & (S[:, 0] <= b - 5)]
            dd = s[-1] - s[0]; tot = dd[1:].sum()
            # user + nice, system + irq + softirq
            return (dd[1] + dd[2]) / tot * ncpu, (dd[3] + dd[6] + dd[7]) / tot * ncpu

        idle = [cores(a, b) for _, a, b in idle_windows(d)]
        iu, isy = st.mean(u for u, _ in idle), st.mean(s for _, s in idle)
        for tag, a, b in runs(d):
            if tag.startswith("fp_"):
                u, s = cores(a, b)
                out.setdefault(tag[3:], []).append((u, s, u + s, iu + isy))
    return out


def main():
    P = polling()
    I = interrupt()
    print("Table 3. Cores kept busy on average while only the FPGA computes")
    print("     polling (runs)        interrupt: user + system = total (idle windows), per node")
    for w in W:
        pv = P[w]
        iv = "; ".join(f"{u:.2f} + {s:.2f} = {t:.2f} ({i:.2f})" for u, s, t, i in I[w])
        print(f"  {w}  {st.mean(pv):5.2f} ({len(pv)})   {iv};  mean total {st.mean(t for _, _, t, _ in I[w]):.3f}")


if __name__ == "__main__":
    main()
