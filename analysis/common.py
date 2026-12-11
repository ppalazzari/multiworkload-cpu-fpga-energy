"""Shared helpers: data locations, power logs, energy integration, runs and timelines.

All paths are relative to the repository, so the scripts run from any directory.
"""
import glob
import gzip
import json
import os
import statistics as st

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
RESULTS = os.path.join(ROOT, "results")

# Workloads, in the order used everywhere (also the execution order on both device classes).
W = ["QP", "NB", "DE", "IM"]
# Names used by the orchestrator in the logs and timelines.
NAME = {"qpdyn": "QP", "nbody": "NB", "deflate": "DE", "algo3": "IM"}


def sessions(campaign):
    """Session folders of a campaign (one per node), sorted."""
    return sorted(d for d in glob.glob(os.path.join(RAW, campaign, "*")) if os.path.isdir(d))


def node(d):
    """'fpga1' or 'fpga2' from a session folder name such as val2_cresco8-fpga1_1126_1644."""
    return os.path.basename(d).split("_")[1].split("-")[-1]


def load_power(d):
    """Power samples of a session as an array of (epoch s, node power W)."""
    f = (glob.glob(os.path.join(d, "*power*.log.gz")) + glob.glob(os.path.join(d, "*power*.log")))[0]
    op = gzip.open if f.endswith(".gz") else open
    rows = []
    with op(f, "rt") as fh:
        for line in fh:
            c = line.split("\t")
            try:
                rows.append((float(c[0]), float(c[1])))
            except (ValueError, IndexError):
                pass  # header
    return np.array(rows)


def energy(P, a, b):
    """Trapezoidal integral of the power samples over [a, b], ends interpolated (J)."""
    m = (P[:, 0] >= a) & (P[:, 0] <= b)
    t = np.concatenate([[a], P[m, 0], [b]])
    p = np.concatenate([[np.interp(a, P[:, 0], P[:, 1])], P[m, 1], [np.interp(b, P[:, 0], P[:, 1])]])
    return float(np.trapezoid(p, t)) if hasattr(np, "trapezoid") else float(np.trapz(p, t))


def idle_windows(d):
    """Idle windows of a session: list of (name, t0, t1)."""
    out = []
    with open(os.path.join(d, "idle_windows.tsv")) as fh:
        for line in fh.readlines()[1:]:
            n, a, b = line.split()
            out.append((n, float(a), float(b)))
    return out


def idle_power(d, P=None):
    """Mean node power in the idle windows of a session, skipping the first 30 s of each (W)."""
    P = load_power(d) if P is None else P
    v = []
    for _, a, b in idle_windows(d):
        m = (P[:, 0] > a + 30) & (P[:, 0] < b)
        v.append(P[m, 1].mean())
    return float(st.mean(v)), [float(x) for x in v]


def runs(d):
    """Runs of a session from runs.tsv: list of (tag, t0, t1)."""
    out = []
    with open(os.path.join(d, "runs.tsv")) as fh:
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) >= 4 and not c[0].startswith("#"):
                out.append((c[0], float(c[2]), float(c[3])))
    return out


def timeline(d, tag):
    with open(os.path.join(d, f"{tag}_timeline.json")) as fh:
        return json.load(fh)


def allocation(j):
    """(x, N, m) of a run from its timeline: units on the FPGA, units per workload, cards used."""
    x = {NAME[k]: v for k, v in j["alloc"].items()}
    N = {NAME[k]: v for k, v in j["units"].items()}
    x = {w: x.get(w, 0) for w in W}
    N = {w: N.get(w, 0) for w in W}
    m = 2 if any(k.startswith("FPGA1") for k in j["sequenze"]) else 1
    return x, N, m


def key(x):
    return tuple(x[w] for w in W)


def spearman(a, b):
    n = len(a)
    ra = {i: k for k, i in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {i: k for k, i in enumerate(sorted(range(n), key=lambda i: b[i]))}
    return 1 - 6 * sum((ra[i] - rb[i]) ** 2 for i in range(n)) / (n * (n * n - 1))


def errors(L, meas, pred):
    """Mean absolute, maximum absolute and mean signed error (%), error = (meas - pred) / pred."""
    e = [(x[meas] / x[pred] - 1) * 100 for x in L]
    return st.mean(map(abs, e)), max(map(abs, e)), st.mean(e)


def outdir():
    os.makedirs(RESULTS, exist_ok=True)
    return RESULTS
