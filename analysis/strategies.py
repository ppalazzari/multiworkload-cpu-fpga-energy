"""Scheduling strategies (Section 6.1.5, Table 10) and Fig. 2.

- online schedulers of StarPU, simulated with the measured parameters: eager/lws (the
  first device class that becomes free takes the next unit), dm (earliest finish) and dmda
  with energy terms; units queued workload by workload in the order QP, NB, DE, IM;
- static strategy by the energy ratio E_C/E_F: offload first the workloads with the largest
  ratio and balance the two device classes;
- measured energies of the optimum and of the alternatives (campaigns V2 and PV).

Usage: python3 analysis/strategies.py      (writes results/fig_gain.pdf)
"""
import os
import statistics as st

import interrupt
import polling
from common import W, outdir
from model import model, params
from slowdown import matrix


def starpu(order, mode, P, alpha=1.0, gamma=1000.0, idle=0.0):
    """Allocation chosen by a StarPU policy, then executed and charged with the model:
    units of a workload are run together, t_cfg per change on the FPGA, a_w once on the CPUs."""
    p = params()
    q = {"C": 0.0, "F": 0.0}; seq = {"C": [], "F": []}
    t = {"C": p["tC"], "F": p["tF"]}; e = {"C": p["EC"], "F": p["EF"]}
    for w in order:
        ends = {d: q[d] + t[d][w] * 1e6 for d in "CF"}  # microseconds, as in StarPU
        if mode == "eager":
            d = "F" if q["F"] <= q["C"] else "C"
        else:
            mn = min(ends.values()); mx = max(q.values()); fit = {}
            for d in "CF":
                if mode == "dm":
                    fit[d] = ends[d] - mn
                else:
                    fit[d] = alpha * (ends[d] - mn) + gamma * e[d][w]
                    if ends[d] > mx:
                        fit[d] += gamma * idle * (ends[d] - mx) / 1e6
            d = min(fit, key=fit.get)
        q[d] += t[d][w] * 1e6; seq[d].append(w)
    x = {w: seq["F"].count(w) for w in W}
    reconf = len([i for i, w in enumerate(seq["F"]) if i == 0 or seq["F"][i - 1] != w])
    N = {w: order.count(w) for w in W}
    T, E = model(x, N, 1, P)
    return x, reconf, T, E


def ratio_strategy(N, P):
    """Offload by decreasing E_C/E_F up to the balance of the two device classes (fixed costs included)."""
    p = params()
    order = sorted(W, key=lambda w: -p["EC"][w] / p["EF"][w])
    x = {w: 0 for w in W}
    for w in order:
        x[w] = N[w]
        TF = sum(x[v] * p["tF"][v] for v in W) + sum(1 for v in W if x[v]) * p["tcfg"]
        TC = sum((N[v] - x[v]) * p["tC"][v] + (p["aC"][v] if N[v] > x[v] else 0) for v in W)
        if TF > TC:  # w is split: best integer near the balance
            return min((model(dict(x, **{w: k}), N, 1, P)[1], dict(x, **{w: k})) for k in range(N[w] + 1))[1], order
    return x, order


def figure(A, B, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
                         "hatch.color": "#6b737c", "hatch.linewidth": 0.6})
    ACC, GR, TXT = "#2a6fdb", "#9aa3ad", "#222"
    fig, ax = plt.subplots(1, 2, figsize=(7.16, 2.3))
    for a, D, t in ((ax[0], A, "(a) interrupt configuration, one card"), (ax[1], B, "(b) polling configuration, one card")):
        o = D[0][1]; y = list(range(len(D)))[::-1]
        for yy, (lab, e, k, r) in zip(y, D):
            if k == "pred":
                a.barh(yy, e, height=0.62, color="white", edgecolor=GR, hatch="/////", lw=0.8)
            else:
                a.barh(yy, e, height=0.62, color=ACC if k == "opt" else GR)
            pc = (r - 1) * 100 if r else (e / o - 1) * 100
            txt = "%.0f kJ" % e + ("" if k == "opt" else "  (+%.0f%%%s)" % (pc, ", pred." if k == "pred" else ""))
            a.text(e + 40, yy, txt, va="center", fontsize=7, color=TXT)
        a.set_yticks(y); a.set_yticklabels([d[0] for d in D], fontsize=7)
        a.set_xlim(0, max(d[1] for d in D) * 1.55); a.set_xlabel("energy, $N_w=30$ (kJ)"); a.set_title(t, fontsize=8.5)
        a.tick_params(axis="y", length=0); a.grid(axis="x", color="#e5e5e5", lw=0.6); a.set_axisbelow(True)
    fig.tight_layout(w_pad=2.5); fig.savefig(path, metadata={"CreationDate": None})


def main():
    p = params()
    Ri, PIi = interrupt.load(); Gi = interrupt.groups(Ri)
    P = st.mean(PIi.values())
    N30 = {w: 30 for w in W}
    opt = Gi[(20, 30, 0, 0, 1, 120)]
    Eopt_pred = model({"QP": 20, "NB": 30, "DE": 0, "IM": 0}, N30, 1, P)[1]
    print(f"Idle power (mean of V2): {P:.1f} W; predicted optimum (20,30,0,0) {Eopt_pred:.1f} kJ\n")

    print("StarPU policies, simulated (units queued workload by workload, QP, NB, DE, IM)")
    fifo = [w for w in W for _ in range(30)]
    sim = {}
    for lab, kw in [("eager/lws", dict(mode="eager")), ("dm (earliest finish)", dict(mode="dm")),
                    ("dmda, default (alpha 1, gamma 1000)", dict(mode="dmda")),
                    ("dmda with energy and idle power", dict(mode="dmda", idle=P))]:
        x, rc, T, E = starpu(fifo, P=P, **kw)
        sim[lab] = (x, E)
        print(f"  {lab:38s} ({','.join(str(x[w]) for w in W)}) reconfigurations {rc}  T {T:.0f} s  "
              f"E {E:.1f} kJ ({(E / Eopt_pred - 1) * 100:+.1f}% vs predicted optimum)")

    xr, order = ratio_strategy(N30, P)
    print("\nEnergy ratio E_C/E_F: " + ", ".join(f"{w} {p['EC'][w] / p['EF'][w]:.1f}" for w in order) +
          f" -> ({','.join(str(xr[w]) for w in W)})")

    def meas(G, k):
        return G[k]["E"], G[k]["Ep"], G[k]["n"]

    rows = [("energy = makespan optimum", (20, 30, 0, 0)), ("juxtaposed single-workload optima", (17, 17, 12, 7)),
            ("energy ratio E_C/E_F", tuple(xr[w] for w in W)), ("all-FPGA", (30, 30, 30, 30)), ("all-CPU", (0, 0, 0, 0))]
    print("\nTable 10. Scheduling strategies, interrupt configuration, N_w = 30, one card")
    for lab, k in rows:
        E, Ep, n = meas(Gi, k + (1, 120))
        print(f"  {lab:36s} {str(k):16s} pred. {Ep:7.1f}  meas. {E:7.1f} ({n})  {(E / opt['E'] - 1) * 100:+6.1f}%")
    for lab in ("eager/lws", "dmda with energy and idle power"):
        x, E = sim[lab]
        print(f"  online, {lab:28s} {str(tuple(x[w] for w in W)):16s} pred. {E:7.1f}  "
              f"{(E / Eopt_pred - 1) * 100:+.1f}% predicted")

    Rp, PIp = polling.load(matrix()); Gp = polling.groups(Rp)
    A = [("energy optimum\n(= makespan optimum)", opt["E"], "opt", None),
         ("online eager/lws", sim["eager/lws"][1], "pred", sim["eager/lws"][1] / Eopt_pred),
         ("juxtaposed optima", Gi[(17, 17, 12, 7, 1, 120)]["E"], "meas", None),
         ("energy ratio $E_C/E_F$", Gi[tuple(xr[w] for w in W) + (1, 120)]["E"], "meas", None),
         ("all on the FPGA", Gi[(30, 30, 30, 30, 1, 120)]["E"], "meas", None),
         ("all on the CPUs", Gi[(0, 0, 0, 0, 1, 120)]["E"], "meas", None)]
    B = [("optimum with interference", Gp[(25, 30, 0, 0, 120)]["E"], "opt", None),
         ("optimum w/o interference", Gp[(20, 30, 0, 0, 120)]["E"], "meas", None),
         ("juxtaposed optima", Gp[(17, 17, 12, 7, 120)]["E"], "meas", None),
         ("energy ratio $E_C/E_F$", Gp[tuple(xr[w] for w in W) + (120,)]["E"], "meas", None)]
    print("\nFig. 2")
    for lab, D in (("(a)", A), ("(b)", B)):
        for l, e, k, r in D:
            pc = (r - 1) * 100 if r else (e / D[0][1] - 1) * 100
            print(f"  {lab} {l.replace(chr(10), ' '):38s} {e:7.1f} kJ {'' if k == 'opt' else f'{pc:+.0f}%'}"
                  f"{' (predicted)' if k == 'pred' else ''}")
    figure(A, B, os.path.join(outdir(), "fig_gain.pdf"))


if __name__ == "__main__":
    main()
