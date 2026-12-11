"""Interrupt configuration, campaign V2: Tables 7-9, the equal-work and random sets
(Section 6.1, Table 8, Fig. 3) and supplement Tables S1-S3.

Predictions use the parameters of C2 and the idle power measured in each V2 session.
Errors are (measured - predicted) / predicted.

Usage: python3 analysis/interrupt.py      (writes results/v2_runs.csv, results/fig_interrupt.pdf)
"""
import csv
import os
import statistics as st

from common import NAME, W, allocation, energy, errors, idle_power, key, load_power, outdir, runs, \
    sessions, spearman, timeline
from model import model, params


def load():
    """All runs of V2 with their predictions (the four 'verifica' runs only check the setup)."""
    R, PI = [], {}
    for d in sessions("V2"):
        P = load_power(d)
        nd = os.path.basename(d).split("_")[1][-5:]
        PI[nd], _ = idle_power(d, P)
        for tag, a, b in runs(d):
            if tag.startswith("verifica"):
                continue
            j = timeline(d, tag)
            x, N, m = allocation(j)
            Tp, Ep = model(x, N, m, PI[nd])
            R.append(dict(node=nd, tag=tag, x=x, N=N, m=m, T=b - a, E=energy(P, a, b) / 1e3, Tp=Tp, Ep=Ep, j=j))
    return R, PI


def groups(R):
    G = {}
    for r in R:
        G.setdefault(key(r["x"]) + (r["m"], sum(r["N"].values())), []).append(r)
    S = {}
    for k, L in G.items():
        f = lambda q: [r[q] for r in L]
        sd = lambda q: st.stdev(f(q)) if len(L) > 1 else 0.0
        S[k] = dict(n=len(L), T=st.mean(f("T")), sT=sd("T"), E=st.mean(f("E")), sE=sd("E"),
                    Tp=st.mean(f("Tp")), Ep=st.mean(f("Ep")), runs=L)
    return S


def is_equal_work(k):
    return sorted(k[:4]) == [0, 0, 21, 30]


def eq_name(k):
    return W[k.index(30)] + "30 + " + W[k.index(21)] + "21"


def pct(a, b):
    return (a / b - 1) * 100


def row(lab, s):
    return (f"{lab:26s} {s['T']:7.1f} ± {s['sT']:4.1f} ({s['n']}) {s['Tp']:7.1f}   "
            f"{s['E']:7.1f} ± {s['sE']:4.1f} ({s['n']}) {s['Ep']:7.1f}")


def fixed_costs(R):
    """Table S2: startup and closure of every workload on each device class over the runs of V2."""
    p = params()
    from params import fit
    C, _ = fit("C2")
    occ = {}
    for r in R:
        for k, L in r["j"]["sequenze"].items():
            cls = "CPUs" if k == "CPU" else "FPGA"
            for i, q in enumerate(L):
                occ.setdefault((NAME[q["workload"]], cls), []).append((i, q["avvio_s"], q["chiusura_s"]))
    print("\nTable S2. Fixed costs: startup (mean, range) and closure over the runs of V2; calibrated in C2")
    skipped = 0
    for cls in ("CPUs", "FPGA"):
        for w in W:
            L = occ[(w, cls)]
            # On the FPGA, a first workload whose bitstream was already on the card is not
            # reprogrammed: its startup (1.1-1.9 s, against 4.3 s or more) is left out of the means.
            av = [a for i, a, _ in L if not (cls == "FPGA" and i == 0 and a < 3.0)]
            skipped += len(L) - len(av)
            cal = (f"{C[(w, 'c')]['fixT']:5.1f} {C[(w, 'c')]['efix'] / 1e3:5.1f}" if cls == "CPUs"
                   else f"{C[(w, 'f')]['fixT']:5.1f}   ---")
            print(f"  {w} {cls:4s} {len(L):3d}  {st.mean(av):5.1f}  {min(av):.1f}-{max(av):.1f}  "
                  f"{st.mean(c for _, _, c in L):4.1f}  {cal}")
    nF = sum(len(occ[(w, 'FPGA')]) for w in W)
    print(f"  FPGA startups without reprogramming, left out of the means: {skipped} of {nF}")


def rates(R):
    """Table S3: time per unit of each segment relative to isolation."""
    p = params()
    out = {}
    for r in R:
        x, N, m = r["x"], r["N"], r["m"]
        seq = r["j"]["sequenze"]
        cards = sorted(k for k in seq if k.startswith("FPGA"))
        segF = [(NAME[q["workload"]], q["t_start"], q["t_end"]) for k in cards for q in seq[k]]
        for k in seq:
            for q in seq[k]:
                w = NAME[q["workload"]]
                if k == "CPU":
                    rel = q["calcolo_s"] / ((N[w] - x[w]) * p["tC"][w])
                    ov = {}
                    for u, a, b in segF:
                        o = max(0.0, min(b, q["t_end"]) - max(a, q["t_start"]))
                        ov[u] = ov.get(u, 0.0) + o
                    u = max(ov, key=ov.get) if ov else None
                    dom = u if u and ov[u] > 0.5 * q["calcolo_s"] else "--"
                    out.setdefault(("CPUs", w, dom), []).append(rel)
                else:
                    i = cards.index(k)
                    units = x[w] // m + (1 if i < x[w] % m else 0)  # units of w on this card
                    out.setdefault(("FPGA", w, ""), []).append(q["calcolo_s"] / (units * p["tF"][w]))
    print("\nTable S3. Time per unit during the runs, relative to isolation: segments, mean, range")
    groups_ = [("FPGA", w, [""]) for w in W] + [
        ("CPUs", "QP", ["QP", "NB", "DE", "IM", "--"]), ("CPUs", "DE", ["QP", "NB", "DE", "IM", "--"]),
        ("CPUs", "NB", ["QP", "NB", "--"]), ("CPUs", "NB", ["IM"]), ("CPUs", "NB", ["DE"]),
        ("CPUs", "IM", ["QP", "NB", "--"]), ("CPUs", "IM", ["DE"]), ("CPUs", "IM", ["IM"])]
    for cls, w, us in groups_:
        L = [v for u in us for v in out.get((cls, w, u), [])]
        lab = "" if cls == "FPGA" else ("(any)" if len(us) == 5 else "(" + ", ".join(us) + ")")
        print(f"  {cls:4s} {w} {lab:14s} {len(L):3d}  {st.mean(L):.3f}  {min(L):.3f}-{max(L):.3f}")


def figure(R, S, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rnd = [r for r in R if r["tag"][0] == "c" and r["tag"][1:].isdigit()]
    o10 = S[(7, 10, 0, 0, 1, 40)]
    eq = [s for k, s in S.items() if k[4] == 1 and k[5] == 120 and is_equal_work(k)]
    opt = S[(20, 30, 0, 0, 1, 120)]
    plt.rcParams.update({"font.size": 8})
    fig, ax = plt.subplots(1, 2, figsize=(7.16, 3.2))
    a = ax[0]
    a.scatter([r["Ep"] for r in rnd], [r["E"] for r in rnd], s=14, marker="o", color="C0", label="model")
    a.scatter([o10["Ep"]], [o10["E"]], s=60, marker="*", color="k", zorder=3, label="optimum")
    a.set_title("(a) random allocations, $N_w = 10$", fontsize=9)
    b = ax[1]
    ys = [s["E"] for s in eq]
    yerr = [[y - min(r["E"] for r in s["runs"]) for y, s in zip(ys, eq)],
            [max(r["E"] for r in s["runs"]) - y for y, s in zip(ys, eq)]]
    b.errorbar([s["Ep"] for s in eq], ys, yerr=yerr, fmt="o", ms=4, color="C0", elinewidth=0.6, capsize=1.5,
               label="model")
    b.scatter([opt["Ep"]], [opt["E"]], s=60, marker="*", color="k", zorder=3, label="optimum")
    b.set_title("(b) equal-work allocations, $N_w = 30$", fontsize=9)
    for a in ax:
        lo, hi = a.get_xlim(); lo2, hi2 = a.get_ylim(); lo = min(lo, lo2); hi = max(hi, hi2)
        a.plot([lo, hi], [lo, hi], "k--", lw=0.6); a.set_xlim(lo, hi); a.set_ylim(lo, hi)
        a.set_xlabel("predicted energy (kJ)"); a.set_ylabel("measured energy (kJ)")
        a.legend(loc="lower right", fontsize=7, frameon=False)
    fig.tight_layout(); fig.savefig(path, metadata={"CreationDate": None})


def main():
    R, PI = load()
    S = groups(R)
    print("Idle power in V2: " + ", ".join(f"{k} {v:.1f} W" for k, v in sorted(PI.items())) +
          f"  (mean {st.mean(PI.values()):.1f} W)")
    print(f"{len(R)} runs (plus 4 runs that only check the setup)\n")
    hdr = f"{'(QP, NB, DE, IM)':26s} {'T (s)':>17s} {'pred.':>7s}   {'E_tot (kJ)':>17s} {'pred.':>7s}"

    print("Table 7. One card: the optimum and its neighbours")
    print(hdr)
    for k, lab in [((20, 30, 0, 0), "(20,30,0,0), opt."), ((21, 30, 0, 0), "(21,30,0,0)"),
                   ((30, 21, 0, 0), "(30,21,0,0)"), ((17, 17, 12, 7), "juxtaposed, (17,17,12,7)")]:
        print(row(lab, S[k + (1, 120)]))
    o = S[(20, 30, 0, 0, 1, 120)]
    for k in [(21, 30, 0, 0), (17, 17, 12, 7)]:
        s = S[k + (1, 120)]
        print(f"  {k}: {pct(s['E'], o['E']):+.1f}% measured, {pct(s['Ep'], o['Ep']):+.1f}% predicted")
    s = S[(30, 25, 0, 0, 1, 120)]
    print(f"  (30,25,0,0), measured but not in the table: E {s['E']:.1f} ± {s['sE']:.1f} ({s['n']})")
    for k, lab in [((0, 0, 0, 0), "all-CPU"), ((30, 30, 30, 30), "all-FPGA")]:
        s = S[k + (1, 120)]
        print(f"  {lab}: T {s['T']:.1f}, E {s['E']:.1f} ± {s['sE']:.1f} ({s['n']}), pred. {s['Ep']:.1f}; "
              f"the optimum uses {-pct(o['E'], s['E']):.0f}% less")

    eq = {k: s for k, s in S.items() if k[4] == 1 and k[5] == 120 and is_equal_work(k)}
    print("\nTable 8. The twelve equal-work allocations, ordered by measured energy")
    order = sorted(eq, key=lambda k: eq[k]["E"])
    for i, k in enumerate(order, 1):
        s = eq[k]
        print(f"  {eq_name(k):12s} {s['T']:6.0f} {s['Tp']:6.0f} {pct(s['T'], s['Tp']):+5.1f}%  "
              f"{s['E']:7.1f} {s['Ep']:7.1f} {pct(s['E'], s['Ep']):+5.1f}%  rank {i}")
    L = list(eq.values())
    mT, xT, bT = errors(L, "T", "Tp"); mE, xE, bE = errors(L, "E", "Ep")
    print(f"  makespan error mean {mT:.1f}% (max {xT:.1f}%), energy error mean {mE:.1f}% (max {xE:.1f}%); "
          f"Spearman {spearman([s['Ep'] for s in L], [s['E'] for s in L]):.2f}; "
          f"range {min(s['E'] for s in L):.0f}-{max(s['E'] for s in L):.0f} kJ "
          f"({pct(max(s['E'] for s in L), min(s['E'] for s in L)):.0f}%)")

    print("\nTable 9. Two cards")
    print(hdr)
    for k, lab in [((30, 30, 0, 0), "(30,30,0,0)"), ((30, 30, 6, 0), "(30,30,6,0), opt."),
                   ((30, 30, 12, 0), "(30,30,12,0)"), ((30, 30, 30, 30), "all-FPGA")]:
        print(row(lab, S[k + (2, 120)]))
    o2 = S[(30, 30, 6, 0, 2, 120)]
    for k in [(30, 30, 0, 0), (30, 30, 12, 0)]:
        s = S[k + (2, 120)]
        print(f"  {k}: {pct(s['E'], o2['E']):+.1f}% measured, {pct(s['Ep'], o2['Ep']):+.1f}% predicted")

    rnd = [r for r in R if r["tag"][0] == "c" and r["tag"][1:].isdigit()]
    print("\nTable S1. Random allocations, N_w = 10")
    for r in sorted(rnd, key=lambda r: r["tag"]):
        print(f"  {r['tag']} ({','.join(str(r['x'][w]) for w in W)}) {r['node'][-1]} {r['T']:5.0f} {r['Tp']:5.0f} "
              f"{pct(r['T'], r['Tp']):+5.1f}%  {r['E']:7.1f} {r['Ep']:7.1f} {pct(r['E'], r['Ep']):+5.1f}%")
    s = S[(7, 10, 0, 0, 1, 40)]
    print(f"  optimum (7,10,0,0) ({s['n']} runs) {s['T']:5.0f} {s['Tp']:5.0f} {pct(s['T'], s['Tp']):+5.1f}%  "
          f"{s['E']:7.1f} {s['Ep']:7.1f} {pct(s['E'], s['Ep']):+5.1f}%")
    mT, xT, bT = errors(rnd, "T", "Tp"); mE, xE, bE = errors(rnd, "E", "Ep")
    print(f"  random: makespan error mean {mT:.1f}% (max {xT:.1f}%), energy error mean {mE:.1f}% (max {xE:.1f}%); "
          f"Spearman {spearman([r['Ep'] for r in rnd], [r['E'] for r in rnd]):.2f}; "
          f"lowest random {min(r['E'] for r in rnd):.1f} kJ, optimum {s['E']:.1f} kJ")

    fixed_costs(R)
    rates(R)

    out = outdir()
    with open(os.path.join(out, "v2_runs.csv"), "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["node", "tag", "m"] + [f"x_{w}" for w in W] + [f"N_{w}" for w in W] +
                    ["T_s", "T_pred_s", "E_kJ", "E_pred_kJ"])
        for r in R:
            wr.writerow([r["node"], r["tag"], r["m"]] + [r["x"][w] for w in W] + [r["N"][w] for w in W] +
                        [f"{r['T']:.1f}", f"{r['Tp']:.1f}", f"{r['E']:.2f}", f"{r['Ep']:.2f}"])
    figure(R, S, os.path.join(out, "fig_interrupt.pdf"))


if __name__ == "__main__":
    main()
