# Energy-optimal allocation of multiple workloads on CPU–FPGA nodes: code and data

This repository accompanies the paper

> P. Palazzari, M. Faltelli, M. Fois, F. Iannone, P. Tommasino,
> *Energy-Optimal Allocation of Multiple Workloads on CPU–FPGA Nodes*,
> submitted to IEEE Transactions on Parallel and Distributed Systems.

It contains the orchestrator that runs the allocations, the workload descriptors,
the script of every measurement campaign, the raw data of all the campaigns
reported in the paper, and the analysis scripts that compute from the raw data the
parameters, the predictions, the tables and the figures of the paper.

Version 1.1 matches the submitted paper. Version 1.0 (Zenodo, same concept DOI)
holds the campaigns of an earlier draft, which the paper no longer uses.

## Reproducing the results

Requirements: Python 3 with `numpy` and `matplotlib`.

```
analysis/run_all.sh
```

runs every analysis in about one minute and writes its output to `results/`
(one text file per script, CSV files of all the runs with their predictions, and
the figures). Each script can also be run alone, from any directory:

| Script | Paper |
|---|---|
| `analysis/params.py` | Table 5: per-unit parameters and fixed costs (C2, PC); $t_\mathrm{cfg}$ in the two configurations |
| `analysis/footprint.py` | Table 3: CPU footprint of the FPGA runtime, polling and interrupt |
| `analysis/interrupt.py` | Tables 7, 8, 9; Section 6.1.2 statistics; Fig. 3; Tables S1, S2, S3 (V2) |
| `analysis/slowdown.py` | Table 11: slowdown matrix (PS) |
| `analysis/polling.py` | Section 6.2: optimum with interference, validation; Tables S4–S7, Fig. S1 (PV) |
| `analysis/strategies.py` | Table 10, Fig. 2: online schedulers (simulated), energy-ratio strategy, measured alternatives |
| `analysis/methods.py` | Section 6.1.1 worked example; integrality-gap bound; the three variants of the procedure against exhaustive search; energy versus makespan optimum and sensitivity to the idle power |

The model and the procedure are in `analysis/model.py`; `analysis/common.py` reads
the raw data. Errors are (measured − predicted) / predicted.

## Contents

| Folder | Content |
|---|---|
| `orchestrator/` | the orchestrator (`run_multi_pin2.py`), the multi-instance CPU worker (`multi_instance_worker_pin2.py`), the workload descriptors (`workloads_qp8_2.json` for one card, `workloads_pin_2.json` for two), the power logger (`power_logger.py`), the `/proc/stat` sampler (`campionatore_stat.py`) and `analyze_power.py`. The footprint campaigns used the previous version of the orchestrator and worker (`run_multi_pin.py`, `multi_instance_worker_pin.py`, `workloads_qp8.json`, `workloads_pin.json`), which differs in how the workloads are started and closed, not in what they run |
| `campaigns/` | one shell script per campaign: checks, idle windows, interleaved runs, logging |
| `analysis/` | the analysis scripts above |
| `data/raw/<campaign>/` | raw data, one folder per node and session |
| `results/` | output of `analysis/run_all.sh` |

The comments in the shell scripts and some field names in the data are in Italian
(`sequenze` = sequences, `avvio` = startup, `calcolo` = computation, `chiusura` =
closure, `ventole` = fans).

## Campaigns

Every campaign ran on both nodes (except the polling footprint, on one node), with
the CPU governor set to `performance` and the units interleaved so that drifts
affect all configurations alike.

| ID | Runtime | Script | Data | Runs | Paper |
|---|---|---|---|---|---|
| C2 | interrupt | `fase_cal2.sh` | `data/raw/C2/` | 32 | parameters and fixed costs: each workload alone on each device class, 2 and 10 units (Table 5, Table S2) |
| V2 | interrupt | `fase_val2.sh` | `data/raw/V2/` | 88 | optima and neighbours, 12 equal-work and 30 random allocations, references, two cards, juxtaposed optima (Section 6.1, Tables 7–10, Fig. 2a, Fig. 3, Tables S1–S3) |
| PC | polling | `fase_pcal.sh` | `data/raw/PC/` | 16 | FPGA parameters with polling, 2 and 10 units (Table 5) |
| PS | polling | `fase_pcoppie.sh` | `data/raw/PS/` | 88 | slowdown matrix: each CPU workload with each FPGA workload, four runs per pair, and each CPU workload alone (Table 11) |
| PV | polling | `fase_pval.sh` | `data/raw/PV/` | 66 | optimum with and without interference, 12 equal-work and 30 random allocations, juxtaposed optima (Section 6.2, Fig. 2b, Tables S4–S7, Fig. S1) |
| footprint, interrupt | interrupt | `fase_cu2.sh` (first phase) | `data/raw/footprint_interrupt/` | 8 | Table 3, interrupt column: each workload alone on the FPGA, 3 units, with `/proc/stat` sampled every 5 s |
| footprint, polling | polling | `fase_fpga1.sh` | `data/raw/footprint_polling/` | 32 + 2 | Table 3, polling column: each workload alone on each device class, 2 and 10 units, with `/proc/stat` sampled every second |

Notes on the runs:

- C2 and PC also contain one run `w_DE` per node, which warms up DE and is not used.
- V2 contains four runs `verifica_*` that only check the setup at the start of each
  node, and four runs of (30,25,0,0) (`opto_*`), which the paper does not report.
- Run tags: `c01`–`c30` random allocations; `<a>30<b>21` equal-work allocations;
  `optn_*`, `opt10_*`, `opt2_*` the optima with $N_w = 30$, $N_w = 10$ and two cards
  (in PV, `optp_*` and `opt10p_*` are the optima with interference and `optn_*` the
  optimum without); `opto_*` (30,25,0,0); `jx_*` juxtaposed optima; `ref_*` references;
  `m2_*` neighbours with two cards; in PS, `p_*` a CPU workload with another on the
  FPGA and `r_*` the CPU workload alone; the allocation of every run is in `runs.tsv`
  and in its timeline.

## Runtime configurations

The two configurations of XRT 2.19 compared in the paper are:

- **polling**, the default: no `xrt.ini`; the driver waits for every compute unit in a
  busy loop, one kernel thread per compute unit.
- **interrupt**: `xrt.ini` with
  ```
  [Runtime]
  ert=false
  ```
  in the environment of the application (`XRT_INI_PATH`), together with the interrupt
  mode of the driver on each card, a setting of the administrator:
  `echo cu > /sys/bus/pci/devices/<BDF>/kds_interrupt`. The campaign scripts check this
  setting before running.

Whether the interrupts are actually delivered can be checked with the counter
`CU INTC` in the file `intc_stat` under the PCI device of the card, which must grow
by one per kernel invocation. On our nodes, loading a bitstream when the setting was
already `cu` sometimes left the compute units without interrupts (every invocation
then ends on a 0.5 s timer); loading the bitstream with `ert=false` and writing `cu`
afterwards restored them.

## Raw data format

Each session folder contains:

- `*_power_*.log.gz`: node power read from the BMC via IPMI, in-band, about once per
  second. Tab-separated columns: Unix time (s), node power (W), ISO time (UTC), BMC
  time stamp.
- `runs.tsv`: one line per run, with tag, allocation and start/end times (Unix time).
- `<tag>_timeline.json`: the units and the allocation of the run and, for every device
  class (`CPU`, `FPGA`, or `FPGA0`/`FPGA1` with two cards), the sequence of workloads
  with their startup, computation and closure times.
- `<tag>.out`: output of the orchestrator for that run.
- `idle_windows.tsv`: start and end of the idle windows (300 s) used to measure
  $P_\mathrm{idle}$; the first 30 s of each are skipped.
- `info.txt`: node, runtime configuration, governor, XRT and kernel versions.
- `xrt.ini` (interrupt configuration), `procstat.tsv` or `stat_*.tsv` (`/proc/stat`
  samples), `ventole.tsv` (every 60 s: Unix time, fan power (W), minimum and maximum
  fan speed (RPM), inlet temperature (°C)), `risultati.csv` (per-run energy written
  by the campaign script).

The energy of a run is the trapezoidal integral of the power samples between its
start and end (`analysis/common.py`, `energy`).

## Platform

Two identical nodes, each with 2 × Intel Xeon Gold 6342 (48 cores) and
2 × AMD Alveo U55C (shell `xilinx_u55c_gen3x16_xdma_base_3`); XRT 2.19, Vitis 2023.1.
The FPGA kernels and the CPU implementations of the workloads are not part of this
repository; the workload descriptors list the programs and their arguments.

## License

The code (orchestrator, campaign scripts, analysis scripts) is released under the
license in the `LICENSE` file. The data (`data/raw/` and `results/`) are released
under the Creative Commons Attribution 4.0 International license (CC BY 4.0,
https://creativecommons.org/licenses/by/4.0/): they can be shared and adapted,
provided that the paper above is cited.
