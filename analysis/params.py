"""Per-unit parameters and fixed costs (campaigns C2 and PC; Table 5 of the paper).

Each workload runs alone on one device class with 2 and 10 units, on both nodes.
Time and energy above idle are linear in the number of units:
  per unit   = (value at 10 - value at 2) / 8
  fixed part = value at 2 - 2 * per unit
C2 (interrupt configuration) gives the CPU and FPGA parameters; PC (polling
configuration) gives the FPGA parameters with polling.

Usage: python3 analysis/params.py
"""
import functools
import json
import os
import statistics as st

from common import W, energy, idle_power, load_power, outdir, runs, sessions, timeline


@functools.lru_cache(maxsize=None)
def fit(campaign):
    """Parameters of a calibration campaign.

    Returns (par, P_idle) where par[(w, cls)], cls in 'c' (CPUs) or 'f' (FPGA), holds
    tu, eu: time (s) and energy above idle (J) per unit;
    fixT, efix: fixed time (s) and energy (J) of the workload;
    av, ch: mean start-up and closing times (s) from the timelines;
    and P_idle is the mean idle power of the campaign (W).
    """
    res, pidle = {}, []
    for d in sessions(campaign):
        P = load_power(d)
        Pi, _ = idle_power(d, P)
        pidle.append(Pi)
        for tag, a, b in runs(d):
            if not tag[0] in "cf" or "_" not in tag:
                continue  # e.g. w_DE, a warm-up run of DE
            T = b - a
            Einc = energy(P, a, b) - Pi * T
            j = timeline(d, tag)
            seq = [v for v in j["sequenze"].values() if v][0][0]
            cls, n, w = tag[0], int(tag[1:].split("_")[0]), tag.split("_")[1]
            res.setdefault((w, cls), {}).setdefault(n, []).append(
                dict(T=T, Einc=Einc, av=seq["avvio_s"], ch=seq["chiusura_s"]))
    par = {}
    for (w, c), D in res.items():
        T2 = st.mean(r["T"] for r in D[2]); T10 = st.mean(r["T"] for r in D[10])
        E2 = st.mean(r["Einc"] for r in D[2]); E10 = st.mean(r["Einc"] for r in D[10])
        tu = (T10 - T2) / 8; eu = (E10 - E2) / 8
        par[(w, c)] = dict(tu=tu, fixT=T2 - 2 * tu, eu=eu, efix=E2 - 2 * eu,
                           av=st.mean(r["av"] for L in D.values() for r in L),
                           ch=st.mean(r["ch"] for L in D.values() for r in L))
    return par, st.mean(pidle)


def derived(tC, EC, tF, EF, P, m):
    """Delta, Delta/(P t_F/m), delta_w, sigma_w and rho_w of one workload (Section 4)."""
    tFb = tF / m
    D = EC - EF
    return dict(Delta=D, ratio=D / (P * tFb), delta=D / (tFb + tC), sigma=tC / (tFb + tC),
                rho=(D + P * tC) / (tFb + tC))


def main():
    C, P0 = fit("C2")
    Pp, _ = fit("PC")
    tcfg = st.mean(C[(w, "f")]["fixT"] for w in W)
    tcfg_p = st.mean(Pp[(w, "f")]["fixT"] for w in W)
    print(f"Idle power (C2): {P0:.1f} W;  t_cfg interrupt {tcfg:.1f} s, polling {tcfg_p:.1f} s "
          f"(polling, per bitstream: " + ", ".join(f"{w} {Pp[(w, 'f')]['fixT']:.1f}" for w in W) + ")\n")
    print("Table 5. Parameters measured in isolation")
    print("w   t_F(s) t_C(s)  E_C(J)  E_F int  E_F poll  a_w(s) alpha(kJ) Delta(J) | Delta/(P tF) m=1 m=2 |"
          " delta m=1 m=2 | sigma m=1 m=2 | rho m=1 m=2")
    out = {"P_idle_C2": P0, "t_cfg_interrupt": tcfg, "t_cfg_polling": tcfg_p, "workloads": {}}
    for w in W:
        c, f, fp = C[(w, "c")], C[(w, "f")], Pp[(w, "f")]
        d1 = derived(c["tu"], c["eu"], f["tu"], f["eu"], P0, 1)
        d2 = derived(c["tu"], c["eu"], f["tu"], f["eu"], P0, 2)
        print(f"{w}  {f['tu']:6.2f} {c['tu']:6.2f} {c['eu']:7.0f} {f['eu']:8.0f} {fp['eu']:9.0f} "
              f"{c['fixT']:7.1f} {c['efix'] / 1e3:9.1f} {d1['Delta']:8.0f} | {d1['ratio']:.2f} {d2['ratio']:.2f} | "
              f"{d1['delta']:.1f} {d2['delta']:.1f} | {d1['sigma']:.3f} {d2['sigma']:.3f} | {d1['rho']:.1f} {d2['rho']:.1f}")
        out["workloads"][w] = dict(t_F=f["tu"], t_C=c["tu"], E_C=c["eu"], E_F=f["eu"], E_F_polling=fp["eu"],
                                   t_F_polling=fp["tu"], a_w=c["fixT"], alpha_w=c["efix"],
                                   fixed_FPGA_interrupt=f["fixT"], fixed_FPGA_polling=fp["fixT"],
                                   startup_CPU=c["av"], closing_CPU=c["ch"],
                                   startup_FPGA=f["av"], closing_FPGA=f["ch"], m1=d1, m2=d2)
    print("\nWorkloads ordered by E_C/E_F: " + ", ".join(
        f"{w} {C[(w, 'c')]['eu'] / C[(w, 'f')]['eu']:.1f}"
        for w in sorted(W, key=lambda w: -C[(w, 'c')]['eu'] / C[(w, 'f')]['eu'])))
    print("Corner thresholds Delta_w / t_F (one card): " + ", ".join(
        f"{w} {(C[(w, 'c')]['eu'] - C[(w, 'f')]['eu']) / C[(w, 'f')]['tu']:.0f} W" for w in W))
    with open(os.path.join(outdir(), "params.json"), "w") as fh:
        json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
