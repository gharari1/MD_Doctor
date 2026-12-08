# MD Doctor reproduction kit

Run MD Doctor and its baselines on the 42-task suite from a fresh clone, on macOS (Apple silicon or Intel), Linux,
or Windows through WSL2. One script asks for API access, checks it with one small request, builds a container
image and runs everything inside containers. The suite, the scorer, the harness and the four arms are the ones our
results come from:

| Arm | Name | What it is | Our code |
|---|---|---|---|
| `B0` | **Baseline** | The agent alone: it rewrites the script from the statement, runs LAMMPS and reports; no checks | harness arm B0 |
| `B1` | **Full LLM check** | B0's rewrite, then a generic LLM re-check of the result after each LAMMPS run (no MD Doctor checks) | arm RVLC, `tools/rvlc`, src `71c4cee06` |
| `D1` | **MD Doctor** | B0's rewrite, then MD Doctor's physics checks (vG1, category-guided) after each LAMMPS run | arm RVG1, `tools/rvG1`, src `71c4cee06` |
| `D2` | **MD Doctor 2** | MD Doctor with its script-only checks moved before the first LAMMPS run, and the statement request made while the script is written (overlap 1) | arm RVD2, `tools/rvD2`, src `1f39d7254` |

B1, D1 and D2 start from B0's rewrite (the "rewrite-first" design). They were designed after our test results were
read, so their results on the test tasks are **in-sample**; they were not independently reviewed, and their
numbers are descriptive. The models: Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5, and **Qwen (API)**, the course API's
`standard` model (very likely Qwen3.6-35B-A3B with thinking off), all through the CS2680 course API.

**Status (2026-12-07).** With the four arms above, built and checked on linux/arm64 (an Apple-silicon Mac under
Docker Desktop): `mddr.sh check` passes in full (LAMMPS smoke, three suite tasks under `suite/validate.py`, and the
toy task under B0, B1, D1 and D2 through the forwarder, the runner and the scorer on the harness's fake model; each
rewrite-first run used its arm's agent, files and pin). The linux/amd64 image of the earlier arm set built and
passed `check` under Rosetta emulation on 2026-12-03; it has not been rebuilt with these arms, nor run on a native
x86 machine. The earlier arm set also ran real batches through the kit on 2026-12-07 (a Haiku 5.5 dev pilot equal
to ours task for task, and one task on Sonnet, Opus, Qwen (API) and self-hosted Qwen); the four arms above have
not yet run on a real model in the kit.

## Quick start

```bash
git clone <this repository> && cd <it>/project_md_dr
bash repro/mddr.sh check        # no API key needed: LAMMPS on your CPU, three suite tasks, the harness on a fake model
bash repro/mddr.sh toy          # asks for API access, then the toy task under every arm
bash repro/mddr.sh              # a menu of everything
```

You need Docker (Docker Desktop on macOS and Windows, Docker Engine on Linux), bash, about 25 GB of free disk for
the image, and 4 or more CPU cores (each run uses 4 MPI processes). On Windows, open a WSL2 shell (for example
Ubuntu) with Docker Desktop's WSL integration on, clone the repository inside WSL and run the script there; the
script refuses Git-Bash and Cygwin. The first command builds the image for your machine's architecture
(linux/amd64 or linux/arm64; about 10-20 minutes).

## Levels

One run at a time, about 1 minute per run on 4 cores (more on a slower machine). Costs are at the CS2680 course
API's prices, projected from our own runs; the script shows the projection for your model and prices before it
starts and asks for a dollar cap.

| Command | What runs | Time | Cost |
|---|---|---|---|
| `check` | No model. LAMMPS's own melt example against the developers' reference logs, the Cu EAM energy and the pair styles; `suite/validate.py` on tasks t40, t28 and t36 (given scripts, correct twins on their held-out seeds); the toy task through the forwarder, runner and scorer containers on the harness's fake model | ~10 min | $0 |
| `toy` | The toy task under every arm (B0, B1, D1, D2) with your model, scored | 3-5 min | about $0.01 on Haiku or Qwen (API), $0.12 on Sonnet, $0.24 on Opus |
| `task t05 D1 [seed]` | One task, one arm, one seed, scored (`task t05 D1,D2` runs both arms in one batch, with one key prompt) | 1-2 min | $0.001-0.10 |
| `pilot` | The 14 dev tasks, every arm, seed 0 (56 runs) | 40-50 min | Haiku ~$0.12, Qwen (API) ~$0.08, Sonnet ~$1.7, Opus ~$3.4 |
| `test` | The 28 test tasks, every arm, seeds 0-2 (336 runs) | 4-5 h | Haiku ~$0.7, Qwen (API) ~$0.5, Sonnet ~$10, Opus ~$20 |

`--arms` picks a subset (for example `--arms B0,D1`). The costs are projections from our test runs at course
prices; the script prints its own projection for your model before it starts.
| `compare <batch folder>` | The three-layer comparison with our runs (below); add `--check <check folder>` for the LAMMPS layer | seconds | $0 |

A stopped batch resumes where it stopped with `--resume <batch folder>` (it keeps its run list, model and cap; the
key is asked again). A file named `STOP` in `<batch>/_driver/` stops it cleanly before the next run.

## API access

The script asks for three things and checks them with one request (`max_tokens` 16) before anything else runs:

1. **Endpoint**: the CS2680 course API (`https://api.cs2680.com/v1`, OpenAI-compatible; the route of our hosted
   runs), the Anthropic API (native, `https://api.anthropic.com`), or any other OpenAI-compatible base URL (OpenAI,
   OpenRouter, or your own vLLM or SGLang server; a plain `http://` URL is allowed for your own server).
2. **Model id**, as that endpoint names it. Ours were `claude-haiku-5.5`, `claude-sonnet-5.5`, `claude-opus-5.5`
   and `standard` (shown as Qwen (API)) at the course API (the Anthropic API names the same models `claude-haiku-5-5` and so on), and
   Qwen3.6-35B-A3B on our own SGLang server. A known model gets our model configuration (sampling, token cap,
   retries, reply handling), our course prices and our dollar caps as defaults; any other model gets a generic
   configuration and you enter its price.
3. **The key**, typed with hidden input.

**Where the key goes.** It is held in a shell variable that is never exported, and reaches containers only on
stdin (`printf` is a shell builtin, so the key never appears in a process list). Only two containers ever see it:
the one-request access check and the forwarder. It is never written to a file, a log, the image, the repository,
an argument list, an environment variable (so not in `docker inspect`) or your shell history. The non-secret
choices (endpoint, base URL, model) are saved in `repro/out/.access` for the next run; the key is asked each time.
The runs themselves never hold the key: they get a random per-batch token that the forwarder accepts, and that
works only on the kit's internal Docker network.

**Dollar cap.** The forwarder prices every reply's usage at the given prices (every prompt token as uncached input,
as our batches did) and refuses every request once the batch's spend reaches the cap; the driver then stops the
batch. The defaults are the caps our batches used for that model (per two arms: Haiku $2 pilot / $4 test, Sonnet
$4 / $20, Opus $6 / $30, Qwen (API) and any other model $2 / $4), scaled by the number of arms (four arms: twice
those); the script asks
before every paid level and you can change it (`--cap`).

## How the arms run in the container

B0 runs as `harness.run_task --arm B0`. B1, D1 and D2 run through their own runners (`tools/rvlc`, `tools/rvG1`,
`tools/rvD2`), which wrap `harness.run_task` with the harness arm B2, D1 or D2 and swap in their agent. Those runners
were written for the Mac and do not pass `--no-kernel-sandbox` on, so the kit calls them through
`container/rv_wrap.py`: in the process that imports them it appends `--no-kernel-sandbox` to the harness command and
gives the settings `kernel_sandbox` off for the arm's own pin; the arms' files are used byte for byte. The image
holds two project roots that differ only in `src/`: `/opt/mddr/project` with src at `71c4cee06` (hook
`2af3c1910953`) for B0, B1 and D1, and `/opt/mddr/project-d2` with src at `1f39d7254` (hook `5617f5f7f9b0`) for
D2; the build checks both hook hashes and that every other file is the same in both. Every batch checks again
that each arm's hook hash is ours of record, and that one `config_hash` holds for all four arms. D2 runs with the
setting of record (overlap 1 on, early diagnostic off). Each run's manifest records the arm's own block (`rvlc`,
`rvG1` or `rvd2`: the agent class, the pin and whether the run's files matched it).

## How a run is isolated

```
repro/mddr.sh (your shell)
 ├─ forwarder container  holds the key; on the default bridge and on the internal network (alias mddr-fw);
 │                       passes only the chat endpoint of one model to the upstream, caps max_tokens, refuses
 │                       the sampling fields our runs did not send, keeps the dollar tally
 ├─ runner container     internal network only (no route to the internet); holds the token; public task files
 │                       only (no suite/private, no runs/, no git); harness, suite and code are root-owned and
 │                       read-only, the runs execute as your user id
 └─ scorer container     no network at all; suite/private and harness/toy/private mounted read-only;
                         suite/score.py, our scorer, unchanged; then the summary and the comparison
```

**This is a separate configuration from our Mac runs, labelled `container-linux-<arch>`.** Our runs executed the
agent under the macOS kernel sandbox (`sandbox-exec`), which does not exist in Linux. Their `config_hash` covers
the LAMMPS binary, every installed package file and the harness source, which all differ in a Linux image.
**Container results are never pooled with the committed batches, and never enter the project's results or the
differences between arms reported there.** The comparison below only tells a person whether their run behaves
like ours. **B1, D1 and D2 results are in-sample** (the arms were designed after our test results were read). What
differs, and how the kit treats it:

| Difference | Treatment |
|---|---|
| No kernel sandbox (`--no-kernel-sandbox`); the scorer's `isolation.kernel_sandbox` check fails and it raises `kernel_sandbox_off` | Listed as a known difference, not counted against the run; isolation comes from the containers above |
| The event log is not append-only by the kernel (`records.events_append_only` false: Linux has no `chflags`) | Listed as a known difference |
| No git history in the image (`git.commit` not recorded) | Listed; the code is identified by its hashes instead |
| The harness needs three small Linux fixes (`patches/harness-linux.patch`: the worker's report socket reads the sender's pid with `SO_PEERCRED` instead of macOS's `LOCAL_PEERPID`; the process tracker reads `/proc` instead of `libproc`; a socket folder falls back to the system temp folder) | Applied to a copy of `harness/` at image build; `harness/` in the repository is unchanged, so our Mac pins still hold |
| The runs execute as your user, which also owns the run folder | Same as on our Mac: a run could rewrite its own event log, which can falsify token, time and run counts but not the status, metric, diagnosis or hashes (harness/README.md, known limits) |
| LAMMPS is the conda-forge Linux build of the same release (22 Jul 2025 Update 6, Open MPI 5.0.11), on an Ubuntu 24.04 base (that aarch64 build needs glibc 2.38) | Trajectories are not bit-identical across builds or CPUs; layer 2 below checks that values stay within the suite's tolerances |
| The image removes the conda compilers' sysroot copies of glibc's own runtime libraries (`libresolv.so.2` and 13 others), so LAMMPS loads Ubuntu's glibc 2.39 libraries; on our Mac, conda's LAMMPS uses macOS's system libraries in the same way | liblammps's RPATH reached into the sysroot, and on amd64 that copy is built for x86-64-v3 (AVX2), so lmp did not load on older x86 CPUs or under Rosetta. `lmp` and `liblammps`, which config_hash covers, are unchanged |
| On Linux aarch64, `velocity ... loop geom` draws different velocities than on x86-64 or a Mac: LAMMPS seeds each atom's generator from a hash of its coordinate bytes read through plain `char`, which is unsigned there. Positions match bit for bit and every velocity differs. With `loop all` the image matches our Mac exactly | The developers' melt logs are reported as not comparable there, and a `loop all` melt against our Mac's logs decides (check 1b). The toy task uses `loop geom`, so its broken value differs slightly (-4.3226 against -4.3249 on our Mac); no suite task's input uses it, though an agent's edit could, and the suite's tolerances cover a new velocity draw as they cover a new seed |
| `harness.pin` pins the default settings, which have the kernel sandbox on | B0's pin comes from `container/pin_container.py`, and B1, D1 and D2's from `container/rv_wrap.py pin`: the same hashes with `kernel_sandbox` off, as `run_task --no-kernel-sandbox` builds its settings. The arms' own pins (H_RVLC, H_RVG1, H_RVD2) include `config_hash`, so they are the container's, not the Mac's values; their agent files are the same (`in_run_files_match_pin`) |
| The rewrite-first runners refuse to start on Linux as committed (no `--no-kernel-sandbox`) | `container/rv_wrap.py` adds it in the importing process; nothing in `tools/` is changed |

## Does my run match yours?

`bash repro/mddr.sh compare <batch folder> [--check <check folder>]` writes `compare.md` beside the batch's
`SUMMARY.md`, in three layers. It is a reproduction check for the person who ran the batch; its numbers are not
results of the project and are never combined with ours.

1. **Exact: code and environment.** The hook hash of every run equals ours of record for its arm (B1 and D1
   `2af3c1910953`, D2 `5617f5f7f9b0`, B0 none); the recorded
   versions of `ursa-ai` (0.18.0), LangChain, LAMMPS and the potentials hash equal those of our runs; the private
   files used for scoring equal ours (by sha256, `reference/private_manifest.sha256`). A failure here means it is
   not our code or environment, and the other layers are not a reproduction.
2. **LAMMPS on your CPU.** The melt example within 1e-4 × max(1, |ref|) of the developers' logs (on our Mac the
   difference is 0; on Linux aarch64 not comparable, see the table above) and its `loop all` variant within the
   same tolerance of our Mac's logs (`reference/smoke/`; 0 in our arm64 image); the correct twins inside tolerance in every held-out seed, their mean within 0.25 tolerance of
   the stored reference, and the broken scripts at least 2 tolerances off (the rules of `suite/validate.py`). The
   tolerances are
   max(5 × seed spread, a floor), so CPU-level differences in a trajectory pass them, as a new seed would.
3. **Agent outcomes.** Repairs on the broken tasks (a run is repaired when the value it reports is within the task's
   tolerance of the reference: the scorer's `within_tolerance`), per arm, against our three-seed test batches of the same model
   (`reference/expected.json`, built from our committed run folders: Haiku 5.5 B0 11/66, B1 60/66, D1 46/66,
   D2 47/66; Sonnet 5.5 51/63, 63/66, 55/63, 59/65; Opus 5.5 56/66, 59/66, 62/66, 56/65; Qwen (API) 3/66, 20/66,
   25/66, 29/66, counted runs). A toy, one task or a dev pilot has no batch of ours to compare with (there is no dev
   pilot of record for these arms) and is reported without layer 3. For each arm, d is your share minus ours per task; the
   estimate is the mean of d and the interval a 95% bootstrap over tasks (10,000 resamples, fixed seed). The run is
   **consistent with ours** when every arm's interval contains 0 and the arms come in the same order. Our own
   three seeds agree on 20 of 22 tasks per arm, which is the size of the noise to expect. Controls declared broken
   and pushed outside tolerance are shown beside it. These are the scorer's verdicts before the blind rulings our
   analyst applied to flagged runs, because that is what your scorer gives too.

A run through another route is a different configuration, and its comparison is descriptive: the native Anthropic
API instead of the course router, or your own server for Qwen3.6-35B-A3B instead of our SGLang server and NVFP4
weights. The course API's `standard` model is not open to outsiders; our analysis found it is very likely the same
Qwen model served with thinking off.

## What a batch folder holds

`<kind>_<model>_<code>_<date>/`: `_driver/` (run list, pins, model configuration, driver log, status, forwarder
description), `_forwarder/` (the forwarder's request log: status, seconds, usage and request ids, never prompts or
keys), `_meta/` (one file per run attempt), one folder per run as `harness.run_task` writes it (manifest, event log,
final files, `score.json`), and `SUMMARY.md`, `summary.json`, `compare.md`, `compare.json`. Batches go to
`repro/out/` unless you pass `--out`.

## Files

| Path | What it is |
|---|---|
| `mddr.sh` | The entry script |
| `Dockerfile`, `stage.sh` | The image, and the staging of its build context from commits (never `suite/private`, `harness/toy/private`, `runs/` or a key) |
| `env/make_locks.sh`, `env/conda-linux-*.lock` | The Linux conda locks (same versions as our Mac's lock, Linux builds) |
| `patches/harness-linux.patch` | The three Linux fixes to a copy of the harness |
| `container/rv_wrap.py` | Runs and pins the rewrite-first arms (B1, D1, D2) with the kernel sandbox off, their files unchanged |
| `forwarder/forward.py` | The forwarder (an adapted copy of `env/course/forward_hosted.py`) |
| `container/` | Inside the image: entrypoint, access check, model configuration, run list, driver, check level, scoring, summary, comparison, cost estimate |
| `models/presets.json` | Endpoints, and per model: our configuration, reference batches, course prices, dollar caps |
| `reference/expected.json`, `reference/make_expected.py` | Our numbers per model and arm (three-seed test batches), the arms' hooks and labels, from `runs/` |
| `reference/private_manifest.sha256`, `reference/make_private_manifest.sh` | sha256 of the private files the scorer reads |
| `tests/` | Host-only tests (below) |

## For maintainers

```bash
python3 repro/tests/test_forwarder.py      # forwarder and access check against a stand-in upstream on loopback
bash repro/tests/test_mddr_sh.sh           # the entry script with Docker stubbed: where the key goes and does not
python3 repro/tests/test_compare.py        # run lists, model configuration, estimate, summary, comparison
python3 repro/reference/make_expected.py --check
bash repro/env/make_locks.sh               # only when the conda pins change (needs Docker and the network)
```

`test_compare.py` checks among other things that the kit's run lists equal our committed ones line for line, and
that comparing our own batch with itself gives d = 0.

## Troubleshooting

- **"only N GB free"**: the build needs about 25 GB on the disk that holds Docker's data (`MDDR_MIN_FREE_GB`
  changes the threshold). Docker Desktop's disk image can be pruned with `docker system prune`, which removes other
  images too; check what it would remove first.
- **MPI errors about shared memory**: the containers get `--shm-size 1g`; a Docker setup that refuses it needs more
  memory assigned in Docker Desktop's settings.
- **Files in the output folder owned by root on Linux**: the containers run as your user id (`id -u`); a folder
  created earlier by another user keeps its owner.
- **The other architecture**: `MDDR_PLATFORM=amd64 MDDR_IMAGE=mddr-repro:amd64 bash repro/mddr.sh build` (then the
  same two variables before `check`) builds and runs the linux/amd64 image on an Apple-silicon Mac under emulation,
  or arm64 on an x86 machine. It is several times slower and only meant for testing that architecture's lock.
- **The access check fails**: the script prints the endpoint's status and message (with any copy of the key
  replaced by REDACTED); nothing else is started.
