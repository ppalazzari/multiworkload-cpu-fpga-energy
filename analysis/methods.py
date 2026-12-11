"""The allocation procedure on the measured parameters (Sections 4 and 6.1).

- worked example of the knapsack with N_w = 30 and one card (Section 6.1.1);
- cost of reconfiguration and juxtaposed single-workload optima (Section 6.1.1);
- integrality-gap bound (Section 4.8);
- the three variants of the procedure against exhaustive search (Section 4.8, Section S2);
- energy versus makespan optimum and sensitivity to the idle power (Section 6.1.5).

The idle power is that of campaign V2 (634 W), as in the comparisons with measurement.

Usage: python3 analysis/methods.py
"""
import itertools
import math
import statistics as st

import numpy as np

from common import W, idle_power, sessions
from model import exact, model, params, prefixes, rho_order, simple


def grid(N, m, P):
    """Model on every integer allocation at once: (allocations, T, E kJ)."""
    p = params()
    X = np.array(list(itertools.product(*[range(N[w] + 1) for w in W])))
    n = np.array([N[w] for w in W]); tF = np.array([p["tF"][w] for w in W]); tC = np.array([p["tC"][w] for w in W])
    EF = np.array([p["EF"][w] for w in W]); EC = np.array([p["EC"][w] for w in W])
    aC = np.array([p["aC"][w] for w in W]); alC = np.array([p["alC"][w] for w in W])
    onF = X > 0; onC = (n - X) > 0
    TF = (np.ceil(X / m) * tF).sum(1) + onF.sum(1) * p["tcfg"]
    TC = ((n - X) * tC).sum(1) + (onC * aC).sum(1)
    T = np.maximum(TF, TC)
    E = (P * T + (X * EF + (n - X) * EC).sum(1) + (onC * alC).sum(1)) / 1e3
    return X, T, E


def optima(N, m, P):
    """Energy optimum and makespan optimum (ties broken by energy) by exhaustive search."""
    X, T, E = grid(N, m, P)
    ie = int(np.argmin(E))
    it = int(np.lexsort((E, np.round(T, 6)))[0])
    return (tuple(int(v) for v in X[ie]), float(T[ie]), float(E[ie])), (tuple(int(v) for v in X[it]), float(T[it]), float(E[it]))


def main():
    p = params()
    P = st.mean(idle_power(d)[0] for d in sessions("V2"))
    N30 = {w: 30 for w in W}
    print(f"Idle power (mean of V2): {P:.1f} W\n")

    # ---- worked example, one card, N_w = 30
    print("Worked example, N_w = 30, one card")
    print("  rho order: " + ", ".join(rho_order(1, P)))
    WC = sum(30 * p["tC"][w] for w in W)
    a = p["aC"]["QP"] + p["aC"]["DE"] + p["aC"]["IM"]
    budget = WC + a - 2 * p["tcfg"]
    wNB = 30 * (p["tF"]["NB"] + p["tC"]["NB"])
    xq = (budget - wNB) / (p["tF"]["QP"] + p["tC"]["QP"])
    print(f"  budget W_C + a_QP + a_DE + a_IM - 2 t_cfg = {WC:.1f} + {a:.1f} - {2 * p['tcfg']:.1f} = {budget:.1f} s; "
          f"N-body weighs {wNB:.1f} s, the remaining {budget - wNB:.1f} s take {xq:.1f} units of QP")
    T20, E20 = model({"QP": 20, "NB": 30, "DE": 0, "IM": 0}, N30, 1, P)
    T19, E19 = model({"QP": 19, "NB": 30, "DE": 0, "IM": 0}, N30, 1, P)
    print(f"  optimum (20,30,0,0): T {T20:.0f} s, E {E20:.1f} kJ; rounding down costs {(E19 / E20 - 1) * 100:.1f}% more")
    rho = ((p["EC"]["QP"] - p["EF"]["QP"]) + P * p["tC"]["QP"]) / (p["tF"]["QP"] + p["tC"]["QP"])
    print(f"  reconfiguration: 2 x rho_QP t_cfg = {2 * rho * p['tcfg'] / 1e3:.1f} kJ (continuous optimum), "
          f"2 x P t_cfg = {2 * P * p['tcfg'] / 1e3:.1f} kJ (integer optimum, {2 * P * p['tcfg'] / 1e3 / E20 * 100:.1f}%)")

    # ---- juxtaposed single-workload optima
    jx = {}
    for w in W:
        Nw = {v: (30 if v == w else 0) for v in W}
        jx[w] = min((model({v: (x if v == w else 0) for v in W}, Nw, 1, P)[1], x) for x in range(31))[1]
    cont = {w: p["tC"][w] / (p["tF"][w] + p["tC"][w]) * 100 for w in W}
    print("  each workload alone, continuous optimum without fixed costs: " + ", ".join(f"{w} {cont[w]:.0f}%" for w in W))
    print("  each workload alone, integer optimum: " + ", ".join(f"{w} {jx[w]} ({jx[w] / 30 * 100:.0f}%)" for w in W) +
          f"  -> juxtaposed allocation ({','.join(str(jx[w]) for w in W)})")
    Ej = model(jx, N30, 1, P)[1]
    print(f"  juxtaposed: {Ej:.1f} kJ predicted, {(Ej / E20 - 1) * 100:+.1f}% vs the optimum")

    # ---- integrality-gap bound
    print("\nIntegrality-gap bound: m * max_w(|Delta_w| + P max(t_F/m, t_C)) relative to the optimum")
    for N_, m in ((30, 1), (30, 2), (10, 1)):
        N = {w: N_ for w in W}
        b = m * max(abs(p["EC"][w] - p["EF"][w]) + P * max(p["tF"][w] / m, p["tC"][w]) for w in W) / 1e3
        e = optima(N, m, P)[0][2]
        print(f"  N_w = {N_:2d}, m = {m}: {b:.1f} kJ of {e:.1f} kJ = {b / e * 100:.1f}%")

    # ---- the three variants against exhaustive search
    print("\nProcedure variants (simple fill, prefixes, enumeration) against exhaustive search")
    for Pi in (P, 500, 400, 300, 250, 200, 150, 100):
        for N_, m in ((30, 1), (30, 2), (10, 1)):
            N = {w: N_ for w in W}
            s, pr, (ex, n) = simple(N, m, Pi), prefixes(N, m, Pi), exact(N, m, Pi)
            (xb, Tb, Eb), _ = optima(N, m, Pi)
            f = lambda r: f"{r[1]} {(r[0] / Eb - 1) * 100:+.2f}%"
            print(f"  P {Pi:5.0f} N {N_:2d} m {m}: simple {f(s)} | prefixes {f(pr)} | enumeration ({n} states) {f(ex)}"
                  f" | exhaustive {xb} {Eb:.1f}")

    # ---- energy versus makespan optimum, sensitivity to the idle power
    print("\nEnergy optimum versus makespan optimum (exhaustive search), N_w = 30")
    for m in (1, 2):
        for Pi in (P, 500, 400, 300, 250, 200, 150, 100):
            (xe, Te, Ee), (xt, Tt, Et) = optima(N30, m, Pi)
            print(f"  m {m} P {Pi:5.0f}: energy opt {xe} T {Te:6.0f} E {Ee:7.1f} | makespan opt {xt} T {Tt:6.0f} "
                  f"E {Et:7.1f} ({(Et / Ee - 1) * 100:+.1f}%)")
    print("  corner thresholds Delta_w / t_F (one card): " +
          ", ".join(f"{w} {(p['EC'][w] - p['EF'][w]) / p['tF'][w]:.0f} W" for w in W))


if __name__ == "__main__":
    main()
