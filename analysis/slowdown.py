"""Polling configuration, campaign PS: slowdown matrix (Table 11).

For each pair, the CPUs process a few units of workload v while the FPGA processes
workload u (runs p_*), and each CPU workload also runs alone in the same session (runs r_*).
The slowdown is the time per unit on the CPUs while both classes compute, divided by the
time per unit with the FPGA idle, from the overlap of the two segments.

Usage: python3 analysis/slowdown.py      (writes results/slowdown.json)
"""
import collections
import json
import os
import statistics as st

from common import NAME, W, outdir, runs, sessions, timeline


def measure():
    ref = collections.defaultdict(list)
    S = collections.defaultdict(list)
    for d in sessions("PS"):
        nd = os.path.basename(d).split("_")[1][-5:]
        J = {t: timeline(d, t) for t, _, _ in runs(d)}
        for t, j in J.items():
            if t.startswith("r_"):
                q = j["sequenze"]["CPU"][0]
                ref[(nd, NAME[q["workload"]])].append(q["calcolo_s"] / j["units"][q["workload"]])
        for t, j in J.items():
            if not t.startswith("p_"):
                continue
            c = j["sequenze"]["CPU"][0]; f = j["sequenze"]["FPGA"][0]
            v, u = NAME[c["workload"]], NAME[f["workload"]]
            n = j["units"][c["workload"]] - j["alloc"][c["workload"]]
            tref = st.mean(ref[(nd, v)])
            o = max(0.0, min(c["t_end"], f["t_end"]) - max(c["t_start"], f["t_start"]))  # both computing
            alone = c["calcolo_s"] - o                                                   # FPGA idle
            S[(v, u)].append(o / (n * tref - alone))
    return S


def matrix():
    """Mean slowdown S[v][u] of CPU workload v while u runs on the FPGA."""
    S = measure()
    return {v: {u: st.mean(S[(v, u)]) for u in W} for v in W}


def main():
    S = measure()
    print("Table 11. Slowdown of a CPU workload (rows) while the FPGA runs another (columns): mean ± sd (runs)")
    print("CPU\\FPGA" + "".join(f"{u:>18s}" for u in W))
    for v in W:
        print(f"{v:8s}" + "".join(f"   {st.mean(S[(v, u)]):6.2f} ± {st.stdev(S[(v, u)]):4.2f} ({len(S[(v, u)])})" for u in W))
    print("\nIndividual runs of the entries that vary:")
    for k in [("QP", "NB"), ("IM", "QP"), ("IM", "NB"), ("IM", "DE"), ("IM", "IM")]:
        print(f"  {k[0]} on the CPUs, {k[1]} on the FPGA: " + ", ".join(f"{x:.2f}" for x in sorted(S[k])))
    with open(os.path.join(outdir(), "slowdown.json"), "w") as fh:
        json.dump({v: {u: dict(mean=st.mean(S[(v, u)]), sd=st.stdev(S[(v, u)]), runs=S[(v, u)]) for u in W}
                   for v in W}, fh, indent=1)


if __name__ == "__main__":
    main()
