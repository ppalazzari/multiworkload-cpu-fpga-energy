"""Energy model, allocation procedure and model with interference.

model(x, N, m, P)        independent workloads (Section 3):
    T_F = sum_w ceil(x_w/m) t_F^w + r t_cfg        (r = workloads with units on the FPGA)
    T_C = sum_w (N_w - x_w) t_C^w + sum_{w on the CPUs} a_w
    E   = P T + sum_w [x_w E_F^w + (N_w - x_w) E_C^w] + sum_{w on the CPUs} alpha_w,  T = max(T_F, T_C)
pmodel(x, N, P, S)       polling configuration: the CPU queue runs in the executed order
    (QP, NB, DE, IM) and each CPU unit is slowed by S[v][u] while workload u is on the
    FPGA; a slowed unit keeps the application energy measured in isolation.
simple / prefixes / exact   the three variants of the procedure (Section 4.8);
brute                       exhaustive search over the integer allocations.
"""
import functools
import itertools
import math
import statistics as st

from common import W
from params import fit


@functools.lru_cache(maxsize=None)
def params():
    C, P0 = fit("C2")
    Pp, _ = fit("PC")
    p = dict(
        tC={w: C[(w, "c")]["tu"] for w in W}, EC={w: C[(w, "c")]["eu"] for w in W},
        tF={w: C[(w, "f")]["tu"] for w in W}, EF={w: C[(w, "f")]["eu"] for w in W},
        aC={w: C[(w, "c")]["fixT"] for w in W}, alC={w: C[(w, "c")]["efix"] for w in W},
        tcfg=st.mean(C[(w, "f")]["fixT"] for w in W), P0=P0,
        # polling configuration: FPGA parameters from PC, CPU parameters as above
        tFp={w: Pp[(w, "f")]["tu"] for w in W}, EFp={w: Pp[(w, "f")]["eu"] for w in W},
        tcfgp=st.mean(Pp[(w, "f")]["fixT"] for w in W),
    )
    return p


def full_N(N):
    return {w: N.get(w, 0) for w in W}


def model(x, N, m=1, P=None):
    """Predicted makespan (s) and node energy (kJ) of allocation x, independent workloads."""
    p = params(); P = p["P0"] if P is None else P; N = full_N(N)
    fp = [w for w in W if x[w] > 0]
    cp = [w for w in W if N[w] - x[w] > 0]
    TF = sum(math.ceil(x[w] / m) * p["tF"][w] for w in fp) + len(fp) * p["tcfg"]
    TC = sum((N[w] - x[w]) * p["tC"][w] for w in cp) + sum(p["aC"][w] for w in cp)
    T = max(TF, TC)
    E = P * T + sum(x[w] * p["EF"][w] + (N[w] - x[w]) * p["EC"][w] for w in W) + sum(p["alC"][w] for w in cp)
    return T, E / 1e3


def pmodel(x, N, P, S=None):
    """Polling configuration, one card. S[v][u]: slowdown of CPU workload v while u is on the FPGA.

    S=None gives the model without interference (only the FPGA parameters change)."""
    p = params(); N = full_N(N)
    segs, t = [], 0.0
    for w in W:
        if x[w] > 0:
            t += p["tcfgp"]; d = x[w] * p["tFp"][w]
            segs.append((t, t + d, w)); t += d
    TF, tc = t, 0.0
    for v in W:
        n = N[v] - x[v]
        if n <= 0:
            continue
        tc += p["aC"][v]          # the fixed part is not slowed
        rem = n * p["tC"][v]      # CPU work, in seconds of isolated execution
        while rem > 1e-9:
            u, nxt = None, float("inf")
            for a, b, w in segs:
                if a <= tc < b:
                    u, nxt = w, b; break
                if a > tc:
                    nxt = min(nxt, a); break
            s = S[v][u] if (S is not None and u is not None) else 1.0
            dt = min(rem * s, nxt - tc); rem -= dt / s; tc += dt
    T = max(TF, tc)
    E = P * T + sum(x[w] * p["EFp"][w] + (N[w] - x[w]) * p["EC"][w] for w in W) + \
        sum(p["alC"][w] for w in W if N[w] - x[w] > 0)
    return T, E / 1e3


# ---------------------------------------------------------------- procedure (Section 4.8)

def energy(x, N, m, P):
    return model(x, N, m, P)[1]


def rho_order(m, P):
    p = params()
    return sorted(W, key=lambda w: -((p["EC"][w] - p["EF"][w]) + P * p["tC"][w]) / (p["tF"][w] / m + p["tC"][w]))


def _balance(states, mu, N, m):
    """Allocation fixed by the states of the workloads other than mu, and the candidate
    values of x_mu: 0, N_mu and the balance point T_F = T_C (fixed costs included)."""
    p = params()
    x = {w: (N[w] if states[w] == "F" else 0) for w in W if w != mu}
    AF = [w for w in x if states[w] == "F"] + [mu]
    AC = [w for w in x if states[w] == "C"] + [mu]
    TF0 = sum(x[w] * p["tF"][w] / m for w in x) + len(AF) * p["tcfg"]
    TC0 = sum((N[w] - x[w]) * p["tC"][w] for w in x) + N[mu] * p["tC"][mu] + sum(p["aC"][w] for w in AC)
    xb = (TC0 - TF0) / (p["tF"][mu] / m + p["tC"][mu])
    return x, [0, N[mu], min(N[mu], max(0, xb))]


def _round(x, mu, xm, N, m, P):
    """Best of the integers around x_mu, and of the multiples of m around it, with the full model."""
    best = None
    for v in {math.floor(xm), math.ceil(xm), m * math.floor(xm / m), m * math.ceil(xm / m)}:
        v = min(N[mu], max(0, v)); y = dict(x); y[mu] = v
        e = energy(y, N, m, P)
        if best is None or e < best[0]:
            best = (e, tuple(y[w] for w in W))
    return best


def _states(states, mu, N, m, P):
    if mu is None:
        x = {w: (N[w] if states[w] == "F" else 0) for w in W}
        return energy(x, N, m, P), tuple(x[w] for w in W)
    x, cands = _balance(states, mu, N, m)
    return min(_round(x, mu, xm, N, m, P) for xm in cands)


def corner(N, m, P):
    """Corner test: the workloads with Delta_w > P t_F^w / m all on the FPGA, if the FPGA then sets the makespan."""
    p = params()
    x = {w: (N[w] if p["EC"][w] - p["EF"][w] > P * p["tF"][w] / m else 0) for w in W}
    TF = sum(x[w] * p["tF"][w] / m for w in W); TC = sum((N[w] - x[w]) * p["tC"][w] for w in W)
    return x if any(x.values()) and TF >= TC else None


def simple(N, m, P):
    """Corner test, then a single fill of the knapsack in the rho order, without fixed costs; O(K)."""
    p = params()
    c = corner(N, m, P)
    if c:
        return energy(c, N, m, P), tuple(c[w] for w in W)
    order = rho_order(m, P)
    budget = sum(N[w] * p["tC"][w] for w in W); x = {w: 0 for w in W}
    for w in order:
        cap = N[w] * (p["tF"][w] / m + p["tC"][w])
        if cap <= budget:
            x[w] = N[w]; budget -= cap
        else:
            return _round(x, w, budget / (p["tF"][w] / m + p["tC"][w]), N, m, P)
    return energy(x, N, m, P), tuple(x[w] for w in W)


def prefixes(N, m, P):
    """The K+1 prefixes of the rho order, fixed costs included; O(K^2)."""
    o = rho_order(m, P)
    return min(_states({w: ("F" if i < j else "C") for i, w in enumerate(o)},
                       o[j] if j < len(W) else None, N, m, P) for j in range(len(W) + 1))


def exact(N, m, P):
    """Enumeration of the (K+2) 2^(K-1) state assignments; O(K^2 2^K)."""
    out = []
    for mu in [None] + W:
        oth = [w for w in W if w != mu]
        for s in itertools.product("CF", repeat=len(oth)):
            out.append(_states(dict(zip(oth, s)), mu, N, m, P))
    return min(out), len(out)


def brute(N, m, P, f=None):
    """Exhaustive search over the integer allocations: (energy kJ, allocation)."""
    f = f or (lambda x: energy(x, N, m, P))
    return min((f(dict(zip(W, v))), v) for v in itertools.product(*[range(N[w] + 1) for w in W]))


def brute_makespan(N, m, P):
    """Integer allocation with the smallest makespan (ties broken by energy)."""
    return min((model(dict(zip(W, v)), N, m, P), v) for v in itertools.product(*[range(N[w] + 1) for w in W]))
