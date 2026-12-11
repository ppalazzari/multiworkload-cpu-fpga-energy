"""Polling configuration, campaign PV: the optimum with interference (Section 6.2.2),
the validation sets (Section 6.2.3), supplement Tables S4-S7 and Fig. S1.

Predictions with interference use the slowdown matrix of PS (slowdown.py); predictions
without interference use the same model with all slowdowns equal to 1. Both use the FPGA
parameters measured with polling (PC) and the idle power of each PV session.

Usage: python3 analysis/polling.py      (writes results/pv_runs.csv, results/fig_random.pdf)
"""
import csv
import itertools
import os
import statistics as st

import interrupt
from common import W, allocation, energy, errors, idle_power, key, load_power, outdir, runs, sessions, \
    spearman, timeline
from model import pmodel
from slowdown import matrix


def load(S):
    R, PI = [], {}
    for d in sessions("PV"):
        P = load_power(d)
        nd = os.path.basename(d).split("_")[1][-5:]
        PI[nd], _ = idle_power(d, P)
        for tag, a, b in runs(d):
            j = timeline(d, tag)
            x, N, m = allocation(j)
            Tp, Ep = pmodel(x, N, PI[nd], S)
            T0, E0 = pmodel(x, N, PI[nd], None)
            R.append(dict(node=nd, tag=tag, x=x, N=N, T=b - a, E=energy(P, a, b) / 1e3,
                          Tp=Tp, Ep=Ep, T0=T0, E0=E0))
    return R, PI


def groups(R):
    G = {}
    for r in R:
        G.setdefault(key(r["x"]) + (sum(r["N"].values()),), []).append(r)
    out = {}
    for k, L in G.items():
        f = lambda q: [r[q] for r in L]
        sd = lambda q: st.stdev(f(q)) if len(L) > 1 else 0.0
        out[k] = dict(n=len(L), T=st.mean(f("T")), sT=sd("T"), E=st.mean(f("E")), sE=sd("E"),
                      Tp=st.mean(f("Tp")), Ep=st.mean(f("Ep")), T0=st.mean(f("T0")), E0=st.mean(f("E0")), runs=L)
    return out


pct = interrupt.pct
name = interrupt.eq_name


def figure(R, G, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rnd = [r for r in R if r["tag"][0] == "c" and r["tag"][1:].isdigit()]
    o10 = G[(9, 10, 0, 0, 40)]
    eq = [s for k, s in G.items() if k[4] == 120 and interrupt.is_equal_work(k)]
    opt = G[(25, 30, 0, 0, 120)]
    plt.rcParams.update({"font.size": 8})
    fig, ax = plt.subplots(1, 2, figsize=(7.16, 3.2))
    a = ax[0]
    a.scatter([r["E0"] for r in rnd], [r["E"] for r in rnd], s=16, marker="o", facecolors="none",
              edgecolors="C3", linewidths=0.8, label="model without interference")
    a.scatter([r["Ep"] for r in rnd], [r["E"] for r in rnd], s=14, marker="o", color="C0",
              label="model with interference")
    a.scatter([o10["Ep"]], [o10["E"]], s=60, marker="*", color="k", zorder=3, label="optimum")
    a.set_title("(a) random allocations, $N_w = 10$", fontsize=9)
    b = ax[1]
    ys = [s["E"] for s in eq]
    yerr = [[y - min(r["E"] for r in s["runs"]) for y, s in zip(ys, eq)],
            [max(r["E"] for r in s["runs"]) - y for y, s in zip(ys, eq)]]
    b.scatter([s["E0"] for s in eq], ys, s=16, marker="o", facecolors="none", edgecolors="C3", linewidths=0.8,
              label="model without interference")
    b.errorbar([s["Ep"] for s in eq], ys, yerr=yerr, fmt="o", ms=4, color="C0", elinewidth=0.6, capsize=1.5,
               label="model with interference")
    b.scatter([opt["Ep"]], [opt["E"]], s=60, marker="*", color="k", zorder=3, label="optimum")
    b.set_title("(b) equal-work allocations, $N_w = 30$", fontsize=9)
    for a in ax:
        lo, hi = a.get_xlim(); lo2, hi2 = a.get_ylim(); lo = min(lo, lo2); hi = max(hi, hi2)
        a.plot([lo, hi], [lo, hi], "k--", lw=0.6); a.set_xlim(lo, hi); a.set_ylim(lo, hi)
        a.set_xlabel("predicted energy (kJ)"); a.set_ylabel("measured energy (kJ)")
        a.legend(loc="lower right", fontsize=7, frameon=False)
    fig.tight_layout(); fig.savefig(path, metadata={"CreationDate": None})


def main():
    S = matrix()
    R, PI = load(S)
    G = groups(R)
    Pm = st.mean(PI.values())
    print("Idle power in PV: " + ", ".join(f"{k} {v:.1f} W" for k, v in sorted(PI.items())) + f"  (mean {Pm:.1f} W)")
    print(f"{len(R)} runs\n")

    # Optimum with interference: exhaustive search over the integer allocations (N_w = 30 and 10)
    for n in (30, 10):
        N = {w: n for w in W}
        L = sorted((pmodel(dict(zip(W, v)), N, Pm, S)[1], v) for v in itertools.product(range(n + 1), repeat=4))
        print(f"Exhaustive search with interference, N_w = {n}, P_idle = {Pm:.1f} W: best "
              + ", ".join(f"{v} {e:.1f} kJ" for e, v in L[:3]))
        if n == 30:
            for v in [(25, 30, 0, 0), (30, 25, 0, 0), (20, 30, 0, 0), (17, 17, 12, 7)]:
                print(f"  {v}: {pct(pmodel(dict(zip(W, v)), N, Pm, S)[1], L[0][0]):+.1f}% predicted")

    others = [((25, 30, 0, 0, 120), "(25,30,0,0), opt."), ((30, 25, 0, 0, 120), "(30,25,0,0)"),
              ((20, 30, 0, 0, 120), "(20,30,0,0)"), ((17, 17, 12, 7, 120), "(17,17,12,7), juxt.")]
    o = G[(25, 30, 0, 0, 120)]
    print("\nTable S7. The optimum with interference, its neighbour, the optimum without interference "
          "and the juxtaposed allocation")
    print(f"{'':22s} {'T (s)':>14s} {'int.':>6s} {'no int.':>7s}   {'E_tot (kJ)':>17s} {'int.':>7s} {'no int.':>7s}")
    for k, lab in others:
        s = G[k]
        print(f"{lab:22s} {s['T']:6.0f} ± {s['sT']:3.0f} ({s['n']}) {s['Tp']:6.0f} {s['T0']:7.0f}   "
              f"{s['E']:7.1f} ± {s['sE']:4.1f} ({s['n']}) {s['Ep']:7.1f} {s['E0']:7.1f}   vs opt. {pct(s['E'], o['E']):+.1f}%")
    L = [G[k] for k, _ in others]
    print(f"  corrected model: energy errors within {max(abs(pct(s['E'], s['Ep'])) for s in L):.1f}%; "
          f"without correction (20,30,0,0) is underestimated by {pct(G[(20, 30, 0, 0, 120)]['E'], G[(20, 30, 0, 0, 120)]['E0']):.0f}%")

    eqk = [k for k in G if k[4] == 120 and interrupt.is_equal_work(k)]
    print("\nTable S4. Makespans, predicted without and with interference")
    for k, lab in others[:1] + others[1:]:
        s = G[k]
        print(f"  {lab:22s} {s['T']:5.0f}  {s['T0']:5.0f} {pct(s['T'], s['T0']):+5.1f}%  {s['Tp']:5.0f} {pct(s['T'], s['Tp']):+5.1f}%")
    for k in sorted(eqk, key=lambda k: G[k]["T"] / G[k]["T0"]):
        s = G[k]
        print(f"  {name(k):22s} {s['T']:5.0f}  {s['T0']:5.0f} {pct(s['T'], s['T0']):+5.1f}%  {s['Tp']:5.0f} {pct(s['T'], s['Tp']):+5.1f}%")

    print("\nTable S5. Energies of the equal-work allocations (poll. rank of Table 8 = row order)")
    for i, k in enumerate(sorted(eqk, key=lambda k: G[k]["E"]), 1):
        s = G[k]
        print(f"  {i:2d} {name(k):12s} {s['E']:7.1f}  {s['Ep']:7.1f} {s['E0']:7.1f}  {pct(s['E'], o['E']):+5.1f}%")
    E = [G[k] for k in eqk]
    for lab, p in (("with", "Ep"), ("without", "E0")):
        m, x, b = errors(E, "E", p)
        print(f"  {lab} the correction: mean error {m:.1f}% (max {x:.1f}%, mean signed {b:+.1f}%), "
              f"Spearman {spearman([s[p] for s in E], [s['E'] for s in E]):.2f}")
    print(f"  range {min(s['E'] for s in E):.0f}-{max(s['E'] for s in E):.0f} kJ "
          f"({pct(max(s['E'] for s in E), min(s['E'] for s in E)):.0f}%)")
    Ri, _ = interrupt.load()
    Gi = interrupt.groups(Ri)
    ki = [k + (1, 120) for k in (kk[:4] for kk in eqk)]
    print(f"  rank correlation with the interrupt configuration: "
          f"{spearman([Gi[k]['E'] for k in ki], [G[k]['E'] for k in eqk]):.2f}")
    T0 = [pct(G[k]["T"], G[k]["T0"]) for k in eqk]
    print(f"  makespans exceed the prediction without interference by {min(T0):.0f} to {max(T0):.0f}%")

    rnd = [r for r in R if r["tag"][0] == "c" and r["tag"][1:].isdigit()]
    print("\nTable S6. Random allocations, N_w = 10")
    for r in sorted(rnd, key=lambda r: r["tag"]):
        print(f"  {r['tag']} ({','.join(str(r['x'][w]) for w in W)}) {r['node'][-1]} {r['T']:5.0f} {r['Tp']:5.0f} "
              f"{pct(r['T'], r['Tp']):+5.1f}%  {r['E']:7.1f} {r['Ep']:7.1f} {pct(r['E'], r['Ep']):+5.1f}%  "
              f"{r['E0']:7.1f} {pct(r['E'], r['E0']):+5.1f}%")
    s = G[(9, 10, 0, 0, 40)]
    print(f"  optimum (9,10,0,0) ({s['n']} runs) {s['T']:5.0f} {s['Tp']:5.0f} {pct(s['T'], s['Tp']):+5.1f}%  "
          f"{s['E']:7.1f} {s['Ep']:7.1f} {pct(s['E'], s['Ep']):+5.1f}%  {s['E0']:7.1f} {pct(s['E'], s['E0']):+5.1f}%")
    for lab, p in (("with", "Ep"), ("without", "E0")):
        m, x, b = errors(rnd, "E", p)
        print(f"  {lab} the correction: mean error {m:.1f}% (max {x:.1f}%)")

    out = outdir()
    with open(os.path.join(out, "pv_runs.csv"), "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["node", "tag"] + [f"x_{w}" for w in W] + [f"N_{w}" for w in W] +
                    ["T_s", "T_pred_s", "T_pred_noint_s", "E_kJ", "E_pred_kJ", "E_pred_noint_kJ"])
        for r in R:
            wr.writerow([r["node"], r["tag"]] + [r["x"][w] for w in W] + [r["N"][w] for w in W] +
                        [f"{r['T']:.1f}", f"{r['Tp']:.1f}", f"{r['T0']:.1f}",
                         f"{r['E']:.2f}", f"{r['Ep']:.2f}", f"{r['E0']:.2f}"])
    figure(R, G, os.path.join(out, "fig_random.pdf"))


if __name__ == "__main__":
    main()
