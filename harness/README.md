# MD Doctor run harness

One runner that every evaluation arm goes through. It wraps the pinned URSA `LammpsAgent` (ursa-ai 0.18.0) thinly: the arms differ only where the plan says they should. Owned by the Setup agent. Run every command from the project root, `project_md_dr/`, with the `mddr` environment's Python (`env/README.md` says how to build it).

## The one command

```bash
source env/qwen/env.sh      # or export the key variable your model configuration names
~/miniconda3/envs/mddr/bin/python -m harness.run_task \
    --arm B1 \
    --task harness/toy/tasks/toy_lj_temperature \
    --out  harness/_scratch/toy_B1 \
    --model harness/models/qwen.json
```

It hashes the task's public files, copies them into a fresh box outside the repository, runs the arm's agent there under the kernel sandbox, runs the reporting step, and leaves a run directory with `manifest.json` and `final/answer.json`. Exit status 0 means the agent finished and its last LAMMPS run exited 0; 2 means it did not (the manifest's `exit_status` says why); 1 means the harness could not run (bad task, missing key, placeholder model configuration).

Options: `--seed N` (repeat index; also sent to the model as its seed where the model supports it), `--hook package.module:attr` (run another hook in a hook arm), `--run-budget`, `--max-revisions`, `--lammps-timeout`, `--task-timeout`, `--mpi-procs`, `--summarize`, `--no-kernel-sandbox`, `--sandbox-root`, `--force`, and, for a batch of record, `--expect-config-hash H` and `--expect-hook-hash H` (refuse to start unless the run's hash is H; `--expect-hook-hash none` for an arm without a hook) and `--require-clean` (refuse to start when `harness/`, `src/` or `env/` have uncommitted changes, when no git commit can be read, when the model server's description is not that of the GPU job recorded in `env/qwen/.state/job`, or when no job is recorded there for a self-hosted model; for a hosted model, when the course forwarder does not describe itself or serves another model or upstream).

A kernel-sandboxed run needs `env/sbcheck/sbsweep` (build it once with `bash env/sbcheck/build.sh`; `env/create_env.sh` does it too). `run_task` and `harness.rerun` refuse to start without it. (Until R1 re-check 3 the helper was `env/sbcheck/sbcheck`; that file, if present, is no longer used.)

### Starting a batch

This is the one way to launch runs of record. It is the reviewer's launch line of R1 re-check 2 (Part 3), with three corrections:
- the hashes come from `python -m harness.pin`;
- the key goes in on a pipe (descriptor 3), not on `env`'s argument list, where other processes of the user could see it for an instant;
- `--expect-hook-hash` is always passed (`none` for B0). zsh passes `${HOOK_HASH:+--expect-hook-hash "$HOOK_HASH"}` as one word, so that form broke the hook arms.

Tested in zsh with the fake server and a fake key on B0, B1 and B2. Run it from a terminal shell (zsh or bash) in the checkout itself, not from an agent session.

Once per GPU job (after `submit.sh`, `start_server.sh`, `tunnel.sh`):

```bash
cd ~/Documents/CS2680/git/project_md_dr
```

```bash
source env/qwen/env.sh
```

```bash
eval "$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 MDDR_QWEN_BASE_URL="$MDDR_QWEN_BASE_URL" MDDR_QWEN_SERVER_INFO="$MDDR_QWEN_SERVER_INFO" ~/miniconda3/envs/mddr/bin/python -m harness.pin --model harness/models/qwen.json)"
```

That sets `H_CONFIG`, `H_B1` and `H_B2D1`. Then, for each run, set `ARM`, `T` (task id), `S` (seed) and `BATCH`, with `HOOK_HASH` = `none` for B0, `$H_B1` for B1, `$H_B2D1` for B2, D1 and D2:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 MDDR_QWEN_BASE_URL="$MDDR_QWEN_BASE_URL" MDDR_QWEN_SERVER_INFO="$MDDR_QWEN_SERVER_INFO" MDDR_KEY_FD=3 ~/miniconda3/envs/mddr/bin/python -m harness.run_task --arm "$ARM" --task "suite/tasks/$T" --seed "$S" --model harness/models/qwen.json --out "runs/$BATCH/${T}__${ARM}__s${S}" --expect-config-hash "$H_CONFIG" --expect-hook-hash "$HOOK_HASH" --require-clean 3< <(printf %s "$MDDR_QWEN_API_KEY")
```

Notes:
- `env -i` gives `run_task` an environment with no credentials. `printf` is a shell builtin, so the key is on no process's argument list. `run_task` reads it from descriptor 3 and gives it to the worker on another pipe.
- A driver written in Python is safe too, since R1 re-check 2. The final `analyze.py` now runs in a session of its own, so it cannot read the driver's starting environment. But the driver's own environment must then hold no credentials either.
- After a new GPU job, source `env.sh` again and recompute the hashes. A different `H_CONFIG` is a new configuration: do not pool across it. `--require-clean` refuses a run whose server description names a different job than `env/qwen/.state/job`.
- `config_hash` now covers the installed files of the packages a run uses, the LAMMPS binary and library, and the potentials. A `pip` or `conda` change during a batch therefore changes it, and `--expect-config-hash` refuses the next run.
- `--require-clean` does not look at ignored files (`harness/_scratch/`, `__pycache__/`). Run batches from the checkout itself, not from an exported copy; a copy without a git repository is refused.

**The runner's conditions** (R1 re-check 4, section 3). Runs of record count only when all six hold:
1. **The launch line.** Every run starts with the line above, exactly as written, in zsh, after `source env/qwen/env.sh` (which records the GPU job in `env/qwen/.state/job`). The pins come fresh from `python -m harness.pin` for that job, and the line passes `--expect-config-hash`, `--expect-hook-hash` (`none` for B0) and `--require-clean`. Recompute the pins after any rebuild of `env/sbcheck/sbsweep`, any new GPU job, and any commit to `harness/`, `src/` or `env/`.
2. **One task at a time.** No other `run_task`, harness self-check or reviewer probe runs alongside.
3. **A watchdog.** If a `run_task` is still running 10 minutes after `agent_end` appears in its `events.jsonl`, or `task_timeout_s` + 15 minutes after it started, send SIGTERM once to that `run_task` process (its pid, not a group) and wait up to 2 minutes. Record the run as hung and not counted, and tell the planner. (Since the R1 re-check 4 fixes no known way remains for a run to hold `run_task`; the watchdog stays as the backstop.)
4. **Every manifest is checked in code**, not by eye, against the list below, before pooling.
5. **The counted verdicts are `suite/score.py`'s**, whose verdict requires the rerun to reproduce the reported value.
6. **Pool only runs made at the commit of the R1 re-check 4 fixes or later** (the commit that added this list: `git log --diff-filter=A --format=%H -- harness/evidence/r1_recheck4_fixes/README.md`), all with one `config_hash`. Runs made earlier have another `config_hash` (the harness code changed) and are not pooled with these.

**Before pooling, check every manifest:**
- `exit_status` is `completed`;
- `config_hash` and `hook_source_hash` are as expected, and `config_changed_during_run` is false;
- `git.commit` is identical and not null, and `git.dirty_harness_or_src` is false;
- `isolation.kernel_sandbox` is true, and `isolation.server_check.matches` is not false;
- every `records` flag is true, or null where it does not apply (`diagnosis_matches_event_log` for B0); `records.worker_report_received` is true, except in a `task_timeout` run (the worker was stopped before it could report);
- `records.events_unparsable_lines` is 0, and `records.links_or_special_files` is empty;
- `processes.sandbox_members_left` is 0 and `processes.sweep_error` is null; `exit_status` is not `sweep_failed` or `box_replaced` (both are failures anyway); `isolation.box_intact` is true;
- `records.worker_report_rejected_messages` is 0 (anything else means a process other than the worker connected to the report socket; since R1 re-check 4 such a connection is closed unread);
- `processes.descendants_stopped` is 0 (the reviewer's condition 4; in a sandboxed run the descendant tracker is no longer used, so anything else means the harness is not what was pinned);
- no `shell` or `python` command in any script under `lammps_runs/`, not only in the final `in.lammps` (the reviewer's condition; `suite/score.py` flags the final script only);
- `tokens.calls` is at most `tokens.requests_started` (each attempt logs a start first), and a B0 run has no verification rounds;
- `events.jsonl` still has the sha256 in `records.events_sha256`.

`suite/score.py` checks only `completed` and the kernel-sandbox flag. Either it checks these too, or the analysis must.

### A hosted batch (the course API: `starter`, `standard`, the Claude 5.5 models)

Added 2026-11-29 (`starter`, `standard`) and 2026-11-30 (the Claude 5.5 models). The arms, settings, hooks and pins are as for Qwen; only the model configuration and the way the box reaches the model differ. Each hosted model has its own forwarder on its own loopback port, outside every box: `env/course/forward.py` for the two models the course API's public model list describes, `env/course/forward_hosted.py` for the others:

| Model | Configuration | Forwarder port | Token cap | Variables (`source env/course/env.sh <model>`) |
|---|---|---|---|---|
| `starter` | `harness/models/starter.json` | 30040 | 16384 | `MDDR_STARTER_BASE_URL`, `MDDR_STARTER_TOKEN` |
| `standard` | `harness/models/standard.json` | 30041 | 32768 | `MDDR_STANDARD_BASE_URL`, `MDDR_STANDARD_TOKEN` |
| `claude-haiku-5.5` | `harness/models/claude-haiku-5.5.json` | 30042 | 32768 | `MDDR_CLAUDE_HAIKU_BASE_URL`, `MDDR_CLAUDE_HAIKU_TOKEN` |
| `claude-sonnet-5.5` | `harness/models/claude-sonnet-5.5.json` | 30043 | 32768 | `MDDR_CLAUDE_SONNET_BASE_URL`, `MDDR_CLAUDE_SONNET_TOKEN` |
| `claude-opus-5.5` | `harness/models/claude-opus-5.5.json` | 30044 | 32768 | `MDDR_CLAUDE_OPUS_BASE_URL`, `MDDR_CLAUDE_OPUS_TOKEN` |
| `gpt-6.2-sol` | `harness/models/gpt-6.2-sol.json` | 30045 | 32768 | `MDDR_GPT62_SOL_BASE_URL`, `MDDR_GPT62_SOL_TOKEN` (landed 2026-11-30; see "`gpt-6.2-sol`, prepared and landed on 2026-11-30") |

For the Claude models the launch line is the same with the model's name in `start.sh`, `env.sh`, `stop.sh` and `--model harness/models/<model>.json`, and that model's two variables in place of `MDDR_STARTER_…`. Each model runs as the service serves it by default: no sampling setting and no reasoning effort is sent. Their forwarder (`forward_hosted.py`) refuses `temperature`, `top_p`, `top_k`, `seed` and `reasoning_effort`, and turns a reply with no text and no tool call, or a `content_filter` or `refusal` finish, into HTTP 502, which ends the run as a model failure. Their `cost.usd` is filled from `price_usd_per_mtok` (the user's account page), with every prompt token priced as uncached input.

The forwarder reads the course key from `~/.config/cs2680/env` itself and keeps it in memory. The run's worker gets only the forwarder's client token, a fresh random string written at each start to `env/course/.state/<model>/token`; it works only on that loopback port, for that one model, while that forwarder runs. A run's profile allows only its own model's port, and each forwarder refuses every other model, so a `starter` run cannot call `standard` or `expert`, nor the other way round.

Once per batch, from a terminal shell in the checkout (here for `starter`; for `standard` replace the name and the two variables):

```bash
bash env/course/start.sh starter
```

```bash
source env/course/env.sh starter
```

```bash
eval "$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 MDDR_STARTER_BASE_URL="$MDDR_STARTER_BASE_URL" ~/miniconda3/envs/mddr/bin/python -m harness.pin --model harness/models/starter.json)"
```

Then, for each run, set `ARM`, `T`, `S`, `BATCH` and `HOOK_HASH` as for Qwen:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 MDDR_STARTER_BASE_URL="$MDDR_STARTER_BASE_URL" MDDR_KEY_FD=3 ~/miniconda3/envs/mddr/bin/python -m harness.run_task --arm "$ARM" --task "suite/tasks/$T" --seed "$S" --model harness/models/starter.json --out "runs/$BATCH/${T}__${ARM}__s${S}" --expect-config-hash "$H_CONFIG" --expect-hook-hash "$HOOK_HASH" --require-clean 3< <(printf %s "$MDDR_STARTER_TOKEN")
```

After the batch:

```bash
bash env/course/stop.sh starter
```

Notes:
- **`config_hash` covers the forwarder.** `model.server` is the forwarder's own description (`GET /mddr/info`): its source hash, the upstream, the model, its token cap, the model id the API reports in replies (`reply_model`), and the model's entry in the course API's public model list (name, quantization, context, maximum output, listed prices, supported parameters). `harness.pin` and `run_task` read it when they start, and `run_task` reads it again at the end, so a forwarder restarted for another model, or with other code, sets `config_changed_during_run`. A restart of the same forwarder changes only the token: source `env.sh` again, and the pins stay. If the course changes the model's entry in its list, the hash changes, and the next run is refused.
- **`--require-clean`** refuses a hosted run when the forwarder does not answer or describes another model or upstream. `isolation.server_check` is then `{"kind": "forwarder", "matches": …}`, and the pre-pooling check "`isolation.server_check.matches` is true" applies as for Qwen.
- **A model-side failure is outside the arm.** A request that fails for good after 3 retries (HTTP 408, 409, 429 or 5xx, a timeout or a dropped connection), or that the API refuses for the key or budget (401, 402, 403), ends the run as `worker_error` with `model_failure` set (status, error, source), even if the hook or the agent would have carried on without the reply. No later request of the run is sent. The runner's rule already treats `worker_error` as outside the arm; `model_failure` says why. A 400, such as a prompt over the context, is not one: upstream fails as it would have.
- **Pre-pooling, in addition:** `model_failure` is null; `model.server.model` is the batch's model and `model.server.upstream` is `https://api.cs2680.com/v1`.
- **Costs.** `tokens` are the API's own counts, as for Qwen (cache reads included). The API reports no cost and its model list gives prices without a unit, so `cost.usd` is null; `cost.listed_pricing` holds the listed prices unchanged.
- **The forwarder's own log** (`env/course/.state/<model>/forward.log`, not committed) has one line per request: time, status, seconds, usage, the API's request id. Neither key nor token, no prompt and no reply. `GET /mddr/stats` gives counts since the start.

## Arms

| Arm | What runs | Entry | Hook |
|---|---|---|---|
| B0 | upstream `LammpsAgent`, the class itself | the given script is passed as `template`; the model rewrites it before anything runs | none |
| B1 | `HookedLammpsAgent` | verbatim: the given `in.lammps` is run exactly as provided | `harness.hook:NoOpHook` (accepts everything) |
| B2 | `HookedLammpsAgent` | verbatim | `md_doctor.hooks:get_hook("B2")` |
| D1 | `HookedLammpsAgent` | verbatim | `md_doctor.hooks:get_hook("D1")` |
| D2 | `HookedLammpsAgent` | verbatim | `md_doctor.hooks:get_hook("D2")` |
| CC | Claude Code, headless (`harness/cc.py`, unverified) | the same files and task text | none |

### Arm parity

B1, B2, D1 and D2 run the same class with the same constructor arguments, the same invocation and the same settings. The hook object is the only thing that differs.

| Setting | Default | B0 | B1 | B2 | D1 | D2 | CC |
|---|---|---|---|---|---|---|---|
| Model | `--model` file | same | same | same | same | same | hosted Claude only |
| Task text (`simulation_task`) | `harness.task.agent_task_text` | same | same | same | same | same | same, plus how to report |
| `template` | the given `in.lammps` | same | same | same | same | same | n/a |
| Potential arguments (no NIST search) | see Potentials | same | same | same | same | same | n/a |
| LAMMPS runs per task (`run_budget`) | 6 | same | same | same | same | same | same |
| `max_fix_attempts` | `run_budget − 1` = 5 | same | same | same | same | same | n/a |
| Verification revisions (`max_revisions`) | 3 | n/a | same | same | same | same | n/a |
| Seconds per LAMMPS run (`lammps_timeout_s`) | 600 | same | same | same | same | same | same |
| Seconds for the agent (`task_timeout_s`) | 3600 | same | same | same | same | same | same |
| MPI processes (`mpi_procs`) | 4 | same | same | same | same | same | same |
| Summary step (`summarize`) | off | same | same | same | same | same | n/a |
| Sandbox, guard, `LAMMPS_POTENTIALS` | on | same | same | same | same | same | same |
| Reporting step | `harness.report.finalize` | same | same | same | same | same | same |
| Verification hook | | none | no-op | generic re-check | MD Doctor, fixed | MD Doctor, adaptive | none |

How to check it from run directories, two ways:

- `config_hash` hashes the settings, the model configuration (including the server's identity, below, but not which GPU job served it), the tool versions with fingerprints of the installed packages, LAMMPS and the potentials, and the harness's own Python source (not `testing/`, `evidence/` or `measure/`). Runs of B0, B1, B2, D1 and D2 made with the same options have the same `config_hash`. It leaves out the arm and the hook by construction, so on its own it shows only that the shared settings agree.
- `agent_config` is read from the agent object each run actually built: every constructor setting `LammpsAgent` keeps, the model object's settings, and hashes of the three inputs. `agent_config.hash` must be equal for B0, B1, B2, D1 and D2 run with the same options. `agent_config.graph_nodes` lists the graph: the hook arms share one; B0's has `_author` and the four NIST-search nodes where the hook arms have `_load_given_script` and `_verify`. The self-checks compare these across B0, B1 and B1 with another hook, and show the comparison fails when one setting (`--mpi-procs`) differs.

The hook is identified by `hook`, `hook_source` (every file under `src/`, listed with hashes, for the implementer's hooks; the module file for any other) and `hook_source_hash`; `arm_config_hash` combines `config_hash` with them.

### Differences from upstream `LammpsAgent`

Arm B0 uses `ursa.agents.lammps_agent.LammpsAgent` itself, with constructor arguments only. `HookedLammpsAgent` (`harness/agent.py`) is a subclass. Its intended differences:

1. `_load_given_script` replaces `_author`. The given `in.lammps` is run as it is. Upstream would have the model rewrite it.
2. `_verify` is a new node between a LAMMPS run that exits 0 and `_post_run`. It calls the hook.
3. `_route_run` has one extra condition: no crash-fix rerun once the run budget is used up.
4. The four nodes that search the NIST potential repository are left out of the graph. They are unreachable in every arm anyway.
5. After the hook revises `in.lammps`, the state's `template` becomes the hook's script (added 2026-11-27). Upstream's crash-fix prompt tells the model to adapt the template; before this change it still showed the given script after a revision, which pointed the crash-fix model back at the faulty script. Before any revision the template is the given script, as in B0; B1 never revises, so nothing changes there.

Consequences of those, found at R1 and the same for B1, B2, D1 and D2:

6. `analyze.py` is run in the working directory before every hook call (to fill `ctx.analysis`), so the hook arms' working directory sees it run once per round; B0's sees it once, at the end. Harmless unless an `analyze.py` writes files.
7. The hook gets its own model object (the same configuration, a separate instance), so its requests are counted apart. URSA binds two `User-Agent` headers on the agent's model; the hook's does not have them. The hook's model also does not recognise upstream's JSON requests by itself (see Model configurations).
8. After a hook revision makes LAMMPS fail, the crash-fix model has the last word on `in.lammps` until the hook is called again. The hook is told when that happened (`ctx.crash_fixes_since_revision`, `ctx.script_from_crash_fix`) and sees what it last wrote (`ctx.revision_files`).
9. `fix_attempts` is never reset, so crash fixes spent before the first success are not available after a revision. The run budget bounds both anyway.

`_entry_router`, `_create_user_potential_wrapper`, `_run_lammps`, `_fix`, `_post_run` and the summary step are upstream code, called unchanged. Timeouts and run counting are not in the agent: they are in the LAMMPS guard, which `mpirun_cmd` points to in every arm, B0 included.

### What the pinned URSA does that the plan's notes did not say

- The summary step is an embedded `ExecutionAgent` with shell, file-writing and download tools, not a single model call. Through Qwen it is slow, expensive, and not harmless. Three measurements:
  - URSA's documented Cu example: 52 model requests, 1.39 million tokens, 6.4 minutes, nearly all of it the summary (`env/ursa_example/RESULT.md`).
  - The toy task, first try: it finished after 111 requests, 2.1 million tokens and 18 minutes, for a 3-second simulation, and left the task's files alone. (That run directory was overwritten and is not kept.)
  - The toy task, second try (`harness/evidence/r1/toy_B1_summarize/`): stopped by hand after 28 minutes, 169 requests and 6.3 million tokens. By then the summary agent had noticed that the script's temperature did not match the statement, edited `in.lammps`, and, without rerunning LAMMPS, overwritten `thermo_avg.dat` and `log.lammps` with invented numbers centred on a value it attributed to the literature. The harness's per-run copy of the real log (`lammps_runs/01/`) was not affected, and the final `analyze.py` failed on the invented file.

  So the summary step can change what an arm reports, after the hook has accepted the run. The harness keeps it **off by default** in every arm (`summarize_results=False`, an upstream option) and `--summarize` turns it on for all arms alike.
- With `chosen_potential` in the state, upstream still calls `chosen_potential.download_files()`, so that route needs an `atomman` potential object. The constructor route (`potential_files`, `pair_style`, `pair_coeff`) needs nothing from the network, so the harness uses that one.
- URSA writes its own files into the working directory (`graph_store.sqlite`, `potential_summaries/`) and a cache under `URSA_CACHE_HOME`. The harness points the cache and URSA's metrics at the run directory.
- URSA builds its graph at the end of the base constructor, before a subclass's own constructor body has finished. `HookedLammpsAgent` sets its attributes before calling `super().__init__`.

## Task layout the harness reads

```
<task dir>/
  task.json     {"id": "...", "statement": "...", "metric": {"name": "...", "units": "..."}, "elements": ["Cu"]}
  in.lammps     the script as given
  analyze.py    prints the metric (see the reporting contract); required
  ...           data and potential files the script reads
```

`elements` is optional. The folder must be **flat**: no subfolders. Upstream shows any token with a `/` in its potential hint as `./basename`, so a file in a subfolder would be named wrongly to the model. A task without `analyze.py`, or with a subfolder, is refused when it is loaded (exit status 1). Every file in the folder is public and is copied into the box. Nothing else is.

The agent is told the statement, then the working-directory contract (which files are present, that the result is taken from `python analyze.py` after the last run, and that the output files `analyze.py` reads must keep their names and format), then the source of `analyze.py`. The text is the same in every `LammpsAgent` arm and is produced by `harness.task.agent_task_text`. It says nothing about faults.

## Reporting contract

This is how the metric gets from a run into `answer.json`. It is deterministic and the same for every arm. The suite builder builds tasks to it.

**1. Every task carries `analyze.py`.** Even when it only reads one number from a file, so that there is exactly one way a metric is extracted. A task without one is refused at load.

**2. What `analyze.py` must do.** Run as `python analyze.py` in the working directory, with no arguments, after the LAMMPS run:

- read the files the LAMMPS run wrote (the log, `fix ave/time` files, dumps);
- print, as the **last non-empty line of stdout**, one JSON object: `{"metric": "<metric name from task.json>", "value": <number>, "units": "<units>"}`. Extra keys are allowed and are kept (`metric_extra` in the answer);
- exit 0, within 120 seconds;
- use only the standard library, numpy, scipy and pandas; no network (the sandbox has none).

**3. The harness, not the agent, produces the number.** After the agent stops, however it stopped, the harness waits for every process still working in the box to end, then runs the final `analyze.py` on the final working directory and writes the value. An agent influences the result only through the files it leaves: `in.lammps`, `analyze.py` and the outputs of its last LAMMPS run. It never types a number into `answer.json`. It can still type one into a submitted file (an `analyze.py` that prints a constant, or a script that writes the analysed file itself); the rerun does not catch that, and `PLAN.md` has the scorer flag those cases for the analyst.

**4. `changed` is computed, not claimed.** The harness hashes the task's files from the task's own folder before the agent starts and keeps the hashes in memory. After the run it compares each final file with them, byte for byte. `changed_files` lists the ones that differ. The `given/` copy in the run directory is read-only inside the sandbox and is checked against the same hashes (`records.given_copy_intact` in the manifest).

**5. How the run ended is part of the answer.** `exit_status` is the manifest's (`completed`, `lammps_failed`, `task_timeout`, `worker_error`, `worker_crashed`) and `last_lammps_returncode` is that of the last LAMMPS run in the working directory (diagnostic runs elsewhere do not count). A value computed from a timed-out or partly written run carries its status with it. The plan's scorer counts only `exit_status: completed`.

**6. The agent's own statement** (`declared_broken`, `fault_family`, `diagnosis`) comes from the hook's decisions in B1, B2, D1 and D2 (the latest decision that sets a field wins; diagnosis texts are joined). The worker sends it to `run_task` after every round on a pipe only the worker holds, never as a file a run's other processes could replace. In arm CC it comes from a `diagnosis.json` that Claude Code is asked to leave; it is read only if it is a plain file, never through a link. Unmodified `LammpsAgent` has no way to state it, so these fields are `null` in B0, and a `diagnosis.json` in a B0 run is ignored (R1 re-check 2, finding 4). They are also `null` in B1, whose hook says nothing. `fault_family` must be one of `units_parameters`, `force_field`, `integration_stability`, `ensemble_thermostat`, `initialization`, `equilibration`, `sampling_uncertainty`, `analysis_extraction`, `none`.

**7. Where it is written.** `<run dir>/final/` holds the submitted files (every given file in its final state, plus any new file the hook wrote) and `answer.json`:

```json
{
  "schema": "mddr.answer/2",
  "task_id": "toy_lj_temperature",
  "arm": "B1",
  "exit_status": "completed",
  "last_lammps_returncode": 0,
  "metric": {"name": "potential_energy_per_atom", "value": -4.3248995, "units": "epsilon"},
  "metric_status": "ok",
  "metric_extra": {"blocks": 20},
  "changed": false,
  "changed_files": [],
  "missing_files": [],
  "declared_broken": null,
  "fault_family": null,
  "diagnosis": "",
  "diagnosis_source": "hook",
  "final_files": {"in.lammps": "<sha256>", "analyze.py": "<sha256>"}
}
```

`metric_status` is `ok`, or the reason there is no value: `no_analyze`, `failed` (non-zero exit), `timeout`, `bad_output` (last line is not that JSON object), `wrong_metric` (name differs from `task.json`), `not_finite`. In those cases `value` is `null` and `metric_error` holds the tail of the output.

**8. Reproducing a reported value.** `python -m harness.rerun --run <run dir>` copies `final/` into a clean box, runs LAMMPS once with the run's own settings, sandbox and guard, then `analyze.py`, and prints the reported and the rerun value. This is the plan's rerun criterion. Whether the two agree, and within what tolerance, is the scorer's decision.

Why this and not something else. Letting the agent write the number would make the result depend on how well a model copies digits, and would make "the number came from the simulation" unverifiable. Having the harness parse the LAMMPS log itself would put extraction logic outside the task, where faults in extraction (a whole fault family in the plan) could not be planted or repaired. A task-owned `analyze.py`, run by the harness, keeps extraction inside the files under test and keeps the number out of the agent's hands.

A consequence to know about: an arm that rewrites `in.lammps` must keep the output files `analyze.py` reads. The task text says so and shows `analyze.py`. Unmodified `LammpsAgent` can still break this, and that counts against it, as it should.

## The verification hook

The interface is in `harness/hook.py`. An implementer writes hooks in `src/md_doctor/` and never needs to edit `harness/`.

```python
from harness.hook import HookContext, HookDecision

class MyHook:
    name = "my-hook"
    def verify(self, ctx: HookContext) -> HookDecision:
        if nothing_wrong(ctx):
            return HookDecision.accept(declared_broken=False)
        return HookDecision.revise(
            files={"in.lammps": new_script_text},          # complete new text of each file to change
            declared_broken=True,
            fault_family="equilibration",
            diagnosis="Averaging started at step 0; moved the start to after equilibration.",
        )
```

**When it is called.** After every LAMMPS run that exits 0, before the summary step. A run that fails goes to `LammpsAgent`'s own crash-fix loop first; the hook sees the run only once it has exited 0.

**What it receives (`HookContext`).**

| Field | Meaning |
|---|---|
| `statement`, `metric_name`, `metric_units` | the task as written in `task.json` (not its id: verification must not depend on which task it is) |
| `workdir` | the box's working directory: `in.lammps`, `analyze.py`, `log.lammps`, every output file |
| `given_dir` | a read-only copy of the task's public files |
| `script`, `given_script`, `analysis_source`, `log_text` | convenience readers for the common files |
| `round` | 1 on the first call in a task, then 2, 3, … |
| `revisions_done`, `max_revisions`, `can_revise` | `can_revise` is false on the last call |
| `runs_used`, `run_budget`, `can_rerun` | LAMMPS runs so far in the task (crash-fix reruns included) and the shared budget, as they were when the hook was called |
| `lammps_timeout_s` | the wall-clock limit of every LAMMPS run, diagnostic runs included |
| `seconds_left` | seconds until the task's limit, read at the moment it is asked |
| `last_run`, `run_history` | return code, stdout, stderr and script of the run being verified and of every earlier run |
| `previous` | the hook's own decisions in earlier rounds |
| `analysis` | result of running the current `analyze.py` on the current outputs: `status`, `value`, `extra` |
| `llm` | a chat model with the run's configuration (a LangChain `BaseChatModel`), separate from the agent's; its requests are logged with source `hook`. An empty reply is retried; nothing else about its requests is changed unless the hook asks for JSON (below) |
| `seed` | the run's seed |
| `revision_files` | the files this hook's last *applied* revision wrote (read-only mapping, name → text); empty before the first |
| `crash_fixes_since_revision`, `script_from_crash_fix` | how many times `LammpsAgent`'s crash-fix loop rewrote `in.lammps` since that revision; when it is above 0 (`script_from_crash_fix` is true), the run being verified ran the crash-fix model's script, not the hook's |

Helpers: `ctx.run_analysis()` runs `analyze.py` again (free). `ctx.run_extra_lammps(script_text, label, copy_files=())` runs a diagnostic script in `workdir/_mddr_extra/<label>/`. That folder gets the script (as `in.lammps`), the task's support files as they are now, and the files named in `copy_files` (paths inside the working directory, such as a restart file the main run wrote). It gets nothing else: not `log.lammps`, not the main run's other outputs. A diagnostic run counts against the shared run budget and has the same wall-clock limit as any run. `ctx.log(kind, **data)` writes a `hook_event` to the run's event log.

**JSON from the model.** A hook that wants a JSON reply asks for it: `ctx.llm.with_json(schema).invoke(messages)` (a JSON Schema dict, or `None` for any object), then `harness.replies.parse_json_reply(reply.content, schema)`, which reads it tolerantly and raises `ValueError` if there is no such object. `with_json` asks the server for constrained output where the model configuration says so, repairs the reply text when needed, and retries an unreadable reply like an empty one. Requests made without it are sent and returned as they are.

**What it returns (`HookDecision`).** `HookDecision.accept(...)` or `HookDecision.revise(files=..., ...)`. Both take `declared_broken`, `fault_family`, `diagnosis` and `evidence` (any JSON-serialisable detail, kept in the event log). `revise` takes `files`, a dict from relative path to complete new text. By default the harness reruns LAMMPS unless only `analyze.py` changed; `rerun=True` or `rerun=False` overrides that.

**What the harness does with it.** The harness owns the loop.

- `accept`: the run goes on to `_post_run`.
- `revise`: the harness writes the files. If a rerun is needed it runs LAMMPS again; a revised script that fails goes through `LammpsAgent`'s crash-fix loop like any failing script; when a run exits 0 the hook is called again. If no rerun is needed the hook is called again directly, on the same outputs with the new `analyze.py`.
- The budget is checked again after `verify()` returns, so diagnostic runs made inside it count. A revision that needs a rerun when the budget is used up is **not written**; the round is recorded as `unresolved` with the reason. Analysis-only revisions still work.
- At most `max_revisions` revisions are applied (default 3). After the last one the hook is called once more with `can_revise=False`, so it can give a final verdict. A `revise` returned then is recorded as `unresolved` and not applied.
- The hook's statement is sent to `run_task` after **every** round, so it survives a timeout or a revised script that never runs cleanly again. It goes on the worker's own pipe, not into a file the run could change; `run_task` writes `hook_diagnosis.json` from it after the run, for reading.
- A hook that raises, or returns something invalid, is treated as `accept`. The error goes into the manifest (`hook_errors`), and the run still completes.
- The harness hashes the working directory before and after each `verify()` call. Files the hook changed without asking for them in its decision are recorded (`hook_side_effects` event; `verification.unrequested_changes` in the manifest). A hook must change files only through `revise`.

**Loading.** B1 uses `harness.hook:NoOpHook`. For B2, D1 and D2 the harness imports `md_doctor.hooks` from `src/` and calls `get_hook("B2" | "D1" | "D2")`, which must return an object with `verify(ctx)`. Anything else can be run with `--hook package.module:attr`, where the attribute is a class, a no-argument factory or an instance; such a module may also sit in the task folder, which is searched last. `src/md_doctor/hooks.py` exists since the implementer's stage 1 (2026-11-26). The harness's self-checks do not run the implementer's hooks: they check the arm-to-hook mapping, and that a hook module that is not there fails at load and says so.

`harness/testing/hooks.py` holds scripted test hooks that exercise each branch of the loop and each protection on the toy task. They are fixtures, not verification.

## Potentials: no NIST search in any arm

Upstream `LammpsAgent` searches the NIST repository through `atomman` unless it is given a user potential (`potential_files`, `pair_style` and `pair_coeff` all set) or a `chosen_potential` in the state. The harness always uses the user-potential arguments, in every arm:

- `potential_files=[]`. An empty list is enough to switch the search off, and nothing needs copying because the task's files are already in the working directory. This also covers plain Lennard-Jones tasks, which have no potential file at all.
- `pair_style` and `pair_coeff` are fixed texts that carry no parameters: "(as set in the provided input script)", plus the list of support files present. Upstream shows them to the model as a hint when it writes or repairs a script. Passing the real lines from the given script would repeat a fault planted in them as trusted information; passing correct values would leak the answer.

So the potential is whatever the given script uses. Files named in a script are found in the working directory first, then in `env/lammps-src/potentials/` through `LAMMPS_POTENTIALS`, which the harness sets for every run. No run downloads anything (the sandbox has no network beyond the model).

## Guards

**The LAMMPS guard (`harness/guard.py`).** Each run gets its own `bin/` directory in the run directory with `mpirun`, `mpiexec`, `lmp` and `lmp_mpi` as links to the guard and a `guard.json` with the run's settings (events file, run budget, time limit, the real executables). `bin/` is first on the agent's `PATH`, `mpirun_cmd` points to `bin/mpirun`, `lammps_cmd` is `lmp`, and `bin/` is read-only inside the sandbox, so the agent cannot change the settings. Nothing about the guard is in the agent's environment.

Every invocation is a counted, timed run, however the script is given (`-in`, `-i`, or on stdin), except information-only calls (`lmp -h`, `mpirun --version`). For each run the guard refuses it beyond the shared budget (exit status 125, with a message), kills it at the wall-clock limit (exit status 124, with a message), records one `lammps_run` event, and keeps the script (or the stdin script, as `stdin.lammps`) and the log under `lammps_runs/NN/`. A launch through `mpirun` or `mpiexec` runs the real launcher with the real `lmp` substituted for `lmp`/`lmp_mpi`, so the ranks are not counted again, and picks a free loopback port for MPI's PMIx server from the pool the sandbox allows (`PMIX_MCA_ptl_tcp_ipv4_port`); MPI ranks talk through shared memory (`OMPI_MCA_btl=self,sm`). LAMMPS results are identical to the unsandboxed ones to every printed digit (the toy task gives −4.3248995 both ways).

**Task timeout and leftovers.** The agent runs in its own process group. When it finishes, or after `task_timeout_s`, the harness:
1. stops that group;
2. without the kernel sandbox only: stops the guard's LAMMPS group, if a process the descendant tracker saw leads it and is still that same process (start time). The id comes from `.lammps_pgid`, which the run can write, so the harness never signals a group the file merely names. With the sandbox the file is not used: step 4 stops LAMMPS;
3. checks that the box is still the folder it created (device and inode); see "The box" below;
4. stops every process in the run's kernel sandbox (below); after the task limit, it first gives them up to 15 s to end on step 1's SIGTERM, so the guard can record the interrupted LAMMPS run. If that sweep cannot run, the run ends as `sweep_failed` (below);
5. as fallbacks, stops processes the descendant tracker saw (without the kernel sandbox only, and only while each pid is still the same process; R1 re-check 4, finding B), processes carrying the run's token, and every process that still has a file or its working directory in the box (only if the box passed step 3).

Only then does the reporting step run. The manifest says `task_timeout`, and an interrupted LAMMPS run is recorded as such.

**Sandbox.** Three layers.

1. The working directory is a fresh box outside the repository (`<per-user temp dir>/mddr-sandbox/<run id>/work`, from `getconf DARWIN_USER_TEMP_DIR`) that holds only the task's public files. It is copied to `<run dir>/work` at the end. The agent gets a private `HOME`, `TMPDIR` and matplotlib configuration folder, and a short `PATH`.
2. On macOS the whole agent process tree (worker, LAMMPS, `analyze.py`, a hook, Claude Code) runs under `sandbox-exec` with a profile written to `<run dir>/sandbox.sb`. The policy it encodes is also in the manifest (`isolation.policy`). Since the R1 re-check:
   - **Reads are an allow list.** Readable: the system's own folders (`/System`, `/usr`, `/bin`, `/sbin`, `/Library`, `/private/etc`, the time zone and dyld databases, `/dev`) and the listing of `/`; the conda environment; `harness/` and `src/`; `env/lammps-src/potentials/`; the run's box, the run directory and the public folder of the task being run. Inside those, still unreadable: any `private/` folder, `harness/_scratch/`, `harness/evidence/`, `harness/measure/`, other runs' boxes. Everything else is unreadable: the rest of the repository (`PLAN.md`, `suite/`, `runs/`, `tests/`, `.git`, the session archives), the home folder (shell history, `.netrc`, `~/.ssh`, the agent tools' stores), the user's temp folder, every agent session's scratch area. File metadata (`stat`, no listing, no contents) is allowed everywhere, as path resolution needs it. The agent's Python reaches the harness through `<run dir>/pylib/harness`, a link, because the project root itself cannot be listed.
   - **Writes are denied everywhere** except the run's box, a few `/dev` nodes (`null`, `zero`, the process's own `tty`, `dtracehelper`, the process's own descriptors; not the user's terminals `/dev/ttys*`, since R1 re-check 2), and in the run directory exactly what the agent's processes write: `.lammps_pgid`, arm CC's `cc_stdout.json` and `cc_stderr.txt`, and the folders `lammps_runs/`, `ursa_metrics/`, `ursa_cache/`. (`worker_result.json` and `hook_diagnosis.json` are not written by the run: the worker reports on its socket, and `run_task` writes them after the run.) The run directory itself, `given/`, `bin/`, `pylib/`, `spec.json` and `sandbox.sb` cannot be written, renamed or added to. MPI's shared-memory files go to the box's `TMPDIR`.
   - **The box stays put** (R1 re-check 3, finding 1). The box itself, its folders (`work`, `home`, `tmp`, `mplconfig`, `tiktoken`) and the run directory's writable folders cannot be removed, renamed, or have their mode, owner or flags changed: `(deny file-write-unlink file-write-create file-write-mode file-write-flags file-write-owner file-write-setugid (literal …))` for exactly those paths. Everything inside them can be written as before. Before, a run could empty its box, remove it and put a link in its place; the end-of-run sweeps then acted on the link's target. The reviewer's tested rule allowed writes only below the folders; that also made the folders look read-only to `access()`, so matplotlib refused its configuration folder, and this form avoids that.
   - **The event log** can only be appended to: the profile allows writing its data and nothing else (no rename, no delete, no flag change), and the file carries the append-only flag while the agent runs (`harness/records.py`). It stays in place because its folder cannot be moved.
   - **Other processes.** Their kernel records (arguments, starting environment) and open files cannot be read: `(deny process-info* (target others))` together with `(deny sysctl-read (sysctl-name-prefix "kern.procargs"))`. Neither rule alone stops a `KERN_PROCARGS2` read (both measured 2026-11-27). Together they hide every record outside the run's own sandbox, as long as the sandboxed process is in another process group from its caller. The reviewer found the records of the same process group readable. So the worker, the final `analyze.py` and `harness.rerun`'s LAMMPS and `analyze.py` each start in a session of their own (R1 re-check 2, finding 3).
   - **Signals** reach only processes in the same sandbox: `(deny signal)` then `(allow signal (target same-sandbox))`. These are the reviewer's rules. A run cannot signal the user's processes (the Qwen tunnel, for one) or another run, and the guard still stops its own LAMMPS group at the limit (R1 re-check 2, finding 5).
   - **LaunchServices and Apple Events** are denied: `(deny mach-lookup (global-name-prefix "com.apple.coreservices.") (global-name-prefix "com.apple.lsd."))` and `(deny appleevent-send)`. Before, a run could write an app bundle into its box and `open` it, and launchd started that program outside the sandbox, as the user (R1 re-check 2, finding 1). `open` now fails with kLSNoExecutableErr.
   - **Network:** outbound connections are denied except to the model endpoint's port (for a loopback endpoint such as the Qwen tunnel, only `localhost:<port>`) and to the 64 loopback ports of the PMIx pool. No DNS, no `ssh`, no GitHub, no other local tunnel. Listening on the model endpoint's port is denied (`(deny network-bind (local ip "*:<port>"))`), so a run cannot take the port while the tunnel is down. A blanket bind rule breaks MPI's out-of-band channel, so other ports stay open to listening. A hosted model is reached through its forwarder on loopback (`starter` 30040, `standard` 30041; "A hosted batch"), so the box again reaches one loopback port and no other host, and has no DNS. The older branch for a non-loopback base URL ("its port on any address, plus the DNS resolver") is still in `sandbox.py`, is used by no configuration, and stays unverified (finding 12 under "Changes after the R1 re-check").
   - **The final reporting step** runs `analyze.py` on a copy of the working directory in a box of its own, in a session of its own, under a second profile built the same way with no run directory (nothing in it readable or writable) and no network. Everything it could otherwise change is read before it runs: the event log (hashed), the hook's statement. Its extra keys (`metric_extra`) are kept up to 16 KB of JSON.
3. The guard (above).

`--no-kernel-sandbox` turns layer 2 off and the manifest records it (`isolation.kernel_sandbox: false`). A sandboxed process cannot start another `sandbox-exec` or apply another profile: `sandbox_apply` is refused (checked 2026-11-27), so every process of a run stays in the run's sandbox for life.

**The box.** Its device and inode are recorded when it is made. Before any sweep, and before anything in it is read, the harness checks (`lstat`, never through a link) that the box path is still that folder. If it is not, the run is recorded as `box_replaced`. A link at the box path is removed without being followed, and an empty folder is made there, so the sweep's marker is still a path only this run's profile may read. The sweeps themselves (`stop_sandbox_members`, `box_processes`) refuse (SweepError) any path that is not the recorded box; `lsof +D` is never given a path that did not pass the check.

**What the harness reads from a run.** Only plain files, and never through a link out of the box (R1 re-check 2, finding 4). Each such file is opened with `O_NOFOLLOW` and size-checked, or tested with `lstat`, so a FIFO cannot block the harness: `.lammps_pgid`, the snapshots in `lammps_runs/` and arm CC's `diagnosis.json`. Submitted files are taken from the working directory only if they resolve to a plain file inside it. The working directory is copied to `<run dir>/work` with links kept as links and special files left out. `records.links_or_special_files` lists every link and special file the run left in `work/` and `lammps_runs/`.

**The worker's report** (its status, the hook's statement) comes on a Unix socket that `run_task` listens on, in `<sandbox root>/_s/`, which no run can write. The worker connects once per message, and `run_task` asks the kernel which process connected (`LOCAL_PEERPID`). Only messages from the worker process itself are kept. A process forked from the worker without exec, a LAMMPS `shell` line, or anything else in the run may connect, but what it sends is counted (`records.worker_report_rejected_messages`) and never used (R1 re-check 3, finding 2). The report is also checked against how the worker exited:
- exactly one result must have come from the worker;
- an exit status of 0 must come with a status other than `worker_error`, and 1 with `worker_error`.

Otherwise the run is `worker_crashed` or `worker_error`, with the reason in `records.worker_report_problem`. A worker that exits without reporting is `worker_crashed`, which is never counted. Code that runs inside the worker process itself (a hook) is the worker, and can still report what it likes; model-written code never runs there.

**The model key and other credentials.** `run_task` restarts itself before doing anything else: it writes the key into a pipe and re-executes itself with an allow-listed environment (`PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TMPDIR`, `TZ`, `TERM`, the variables the model configuration names, and `MDDR_*`; never a name containing KEY, TOKEN, SECRET, PASSWORD, AUTH, CREDENTIAL, COOKIE or SESSION). The kernel keeps every process's starting environment, readable by other processes of the same user, so deleting a variable is not enough; after the restart, a credential the caller had (the course key, a login token) is in no record of the run's processes. The agent process is built with a new environment from scratch and gets the key on its stdin, reads it, and points stdin at `/dev/null`. What remains: a hook can read the key from `ctx.llm`, since it is ordinary Python in the same process; the process that started `run_task` keeps its own starting environment (start batches from `env -i`, above); and other processes of the user keep theirs. Inside the sandbox those records are unreadable (above), but outside a run any process of the user can read them; only a separate macOS account or a VM closes that (for the user's decision). In arm CC the key is in Claude Code's environment by design.

**Processes that outlive the run.** Since R1 re-check 2 (finding 2) the harness finds every process of a run by its kernel sandbox, whatever its ancestry, environment or working directory. `env/sbcheck/sbsweep` (before R1 re-check 3, `sbcheck`), a C helper, asks the kernel (`sandbox_check`) about each process whose real uid is the user's: is it sandboxed, may it read this run's box, and may it read `<sandbox root>/_sentinel`? A process is the run's when it is sandboxed, may read the box and may not read the sentinel. Only this run's profile allows its box, and every run's profile denies the sentinel. Other applications' sandboxes, which may read both, are left out. The method is the reviewer's (`reviews/r1_recheck/probes/sandbox_check_test.py`); the helper is needed because ctypes cannot call the variadic `sandbox_check` correctly on arm64.

Since R1 re-check 3 the helper does the whole sweep itself (`sbsweep stop`; the method of the reviewer's `sbstop.c`):
- it lists processes with `proc_listallpids`, so nothing is forked and a user out of process slots can still sweep;
- it sends SIGSTOP to each member the moment it finds it, so a process that changes its pid every few milliseconds by forking cannot outrun the sweep (stopped, it cannot fork);
- when three passes in a row find nothing new, it SIGKILLs every stopped member and confirms none is left.

Before looking at any process, the helper refuses (exit 3) unless:
- the box is a real folder (not a link), directly inside the folder that holds a real `_sentinel` folder;
- the box has the recorded device and inode.

So a sweep pointed at anything else, such as a folder that ordinary programs of the user may read, does nothing. The reviewer's review tool, pointed at a run folder in `~/Documents`, killed the user's iCloud and Google Drive agents; that cannot happen through the harness. `sbsweep list` lists without signalling, for tests.

**Fails closed.** A sweep that cannot run (the helper missing, failing, killed, printing nothing or something else, refusing, or not startable) raises `SweepError`; it is tried three times, then the run ends as `sweep_failed`. `processes.sweep_error` says why, `answer.json` carries that status, and `run_task` exits 1. It is never read as "no process left" (R1 re-check 3, finding 3).

Every such process is killed:
- after the agent phase, before anything the run left is read;
- after the reporting step, for that step's own box;
- when `run_task` receives SIGTERM, SIGINT or SIGHUP;
- in `harness.rerun`.

The older means stay as fallbacks, and are all there is without the kernel sandbox:
- the descendant tracker, which polls the process table every 0.5 s (since R1 re-check 4 only without the kernel sandbox, and it signals a pid only while it is the same process);
- the per-run `MDDR_TOKEN` in the environment, now given to the reporting step too;
- the box sweep.

The manifest counts each (`processes`), with `sandbox_members_left` (0 unless the kill failed) and `sweep_error`. The event log keeps its append-only flag until the manifest is written; `records.events_sha256` is its hash at that point.

**Known limits.**
- The real `lmp` and `mpirun` are in the conda environment's `bin/`, which is on `PATH` after the guard (Python and the MPI launcher need it), and Python's `lammps` module is installed. An agent that calls them directly runs LAMMPS uncounted and untimed (R1 re-check, finding 11; deferred). The `LammpsAgent` arms always launch through the guard. An uncounted run needs a `shell` line in a LAMMPS script, model-written `analyze.py` code (B2 and D1 revisions) or hook code.
- **Event-log appends can falsify counts, not results.** Any process of the run, not only a hook, can append events to the log: a LAMMPS `shell` line, or an `analyze.py` the hook runs.
  - What such lines can change in the manifest (R1 re-check 3, Part 1): token counts, seconds in the model, request counts, verification rounds and revisions, `unrequested_changes`, and LAMMPS start counts (`lammps.runs`).
  - What they cannot change: `exit_status`, the metric, the diagnosis (`declared_broken`, `fault_family`, `diagnosis`), `changed`, the file hashes, `config_hash` and `agent_config`. The status and the statement come from the worker's own report on its socket; the metric comes from the harness's final analysis; `changed` and the hashes come from the harness's own hashing; the first `agent_config` line wins, and the worker writes it before anything else runs.
  - Signs of forging: `records.run_events_match_snapshots` false; `tokens.calls` above `tokens.requests_started`; verification rounds in a B0 run. Token and cost comparisons between arms should be cross-checked against the server's own log for the batch.
  - The guard's own run counting is unaffected for its budget: it writes its start lines under a lock and refuses runs beyond the budget, though forged start lines can make it refuse early. `records.diagnosis_matches_event_log` is false when the logged decisions disagree with the statement on the pipe, for example after forged `verify_round` lines. Since R1 re-check 2 every event line starts with a newline, so a line left without one cannot hide the next event, and `records.events_unparsable_lines` counts such lines. For arm CC, which has no hook, an event writer outside the sandbox reached over a pipe would be needed (finding 6, deferred).
- A hook can still write the snapshots in `lammps_runs/`; they are checked against the event log's hashes (`records.run_snapshots_match_event_hashes`). The side-effect check covers files in the working directory only.
- **Tasks must run one at a time** for runs of record. The PMIx port pool lets two concurrent runs connect to each other's loopback ports. They cannot signal each other (each run is its own sandbox) or read each other's files, but this was not tested between runs. `cost.gpu_minutes` is the task's wall time, which is exact only when one task runs at a time. A single GPU server serves one batch anyway.
- `stat` works on every path, so sizes and times of private files and session logs are visible. Contents and listings are not.
- **Hosted models (2026-11-29).** What a run can do through its forwarder that it could not through the Qwen tunnel:
  - spend the course budget: each request costs the user's course allowance, where the Qwen tunnel cost only GPU time;
  - send text to an outside service: prompts leave the Mac for `api.cs2680.com`, where through the tunnel they reached only the user's own GPU job.

  What it can no longer do: through the Qwen tunnel, the holder of the server key could reach every SGLang endpoint of that server. Through the forwarder, only `POST /v1/chat/completions` for the one model passes, non-streaming, with `n` 1 and `max_tokens` at most the cap. Embeddings, the model list, other models and other paths are refused.
  - Only the worker holds the token; the hook runs inside it. A LAMMPS `shell` line or a model-written `analyze.py` can reach the port but has no token. The worker gets the token as it got the Qwen key: on a pipe, never in an environment or a file.
  - The forwarder does not cap the number of requests or tokens per run. The arms' own limits (run budget, revisions, re-asks, retries) and the task's 3600 s bound them.
  - The API publishes no rate limit and no budget endpoint, and its replies carry no rate-limit header. Its error body has `retry_after` and `queue_size` fields, so it may queue or limit; none was seen. Both models were down for a few minutes at a time on 2026-11-29 (HTTP 503 to every request, while the other models answered); such runs end `worker_error` with `model_failure` set.
  - Any program of the user that reads the token file can use the forwarder while it runs (the file is mode 0600 in a 0700 folder). Stop the forwarder after a batch.
- `src/` is readable in every arm, B0 and B1 included, and `harness/` is readable too; neither holds suite data.

## Run directory

```
<out>/
  manifest.json        the record of the run (below)
  final/               the submission: final in.lammps, analyze.py, support files, task.json, answer.json
  work/                the whole working directory as the agent left it
  given/               the task's public files as given (read-only during the run)
  bin/                 the run's guard: mpirun, mpiexec, lmp, lmp_mpi, guard.json (read-only during the run)
  pylib/harness        a link to harness/: the agent's import path (read-only during the run)
  lammps_runs/NN/      input script (or stdin.lammps) and log of each LAMMPS run, in order
  events.jsonl         every model request, LAMMPS run and verification round, as it happened (append-only until the
                       manifest is written; each event line starts with a newline, so read it skipping blank lines)
  hook_diagnosis.json  the hook's statement about the task (hook arms), written by run_task after the run from the
                       worker's pipe
  worker_result.json   the worker's status, written by run_task after the run from the worker's pipe
  spec.json            what the worker was told (no secrets)
  sandbox.sb           the kernel sandbox profile used
  worker.log, ursa_metrics/, ursa_cache/
```

`manifest.json` holds:

| Field | What it is |
|---|---|
| `run_id`, `task_id`, `arm`, `seed`, `command` | identity |
| `hook`, `hook_source`, `hook_source_hash` | which hook, and every file it is made of, with hashes |
| `model`, `model_health` | the model configuration (with the key variable's name, never the key; `model.server` describes the self-hosted server, or for a hosted model the forwarder and the model's entry in the course API's list), and the `/health` poll made before the task |
| `settings`, `config_hash`, `arm_config_hash`, `agent_config` | the shared settings, and the configuration of the agent actually built |
| `config_changed_during_run` | `config_hash` or the hook's source hash computed again at the end differs from the start |
| `start_time`, `end_time`, `wall_seconds`, `agent_seconds` | time |
| `exit_status`, `agent_error`, `hook_errors` | how it ended |
| `tokens` | requests (`calls`, every attempt, retries included; `requests_started`, and `cut_off`, started but never ended, as by the task timeout; `transport_errors`), input, output, cache-read, reasoning tokens and seconds in the model, in total and `by_source` (`agent`, `hook`); `retries`, `empty_replies`, `json_repaired`, `json_invalid` count attempts by outcome (each attempt is also an `llm_call` event with `attempt`, `retry`, `outcome`, `finish_reason`, `seed`, `json_request`) |
| `cost` | `usd` when the model configuration has a price, otherwise `gpu_minutes` (self-hosted); for a hosted model `usd` null, a `note`, and `listed_pricing` |
| `model_failure` | hosted models only: null, or the model-side failure that ended the run (status, error, source, attempts) |
| `lammps` | number of runs (`runs`: every run started, counted from the guard's `lammps_run_start` events; `ended`), seconds, timeouts, refusals, `last_main_returncode`, one entry per run (with `script_on_stdin`, `interrupted`) |
| `verification` | rounds, revisions, `unresolved`, `unrequested_changes`, one entry per round (with the reason a revision was not applied) |
| `answer` | the headline of `answer.json` |
| `records` | the pre-run hashes of the given files, `given_copy_intact`, `events_append_only`, `events_unchanged_by_reporting_step`, `events_sha256` (the log when the manifest was written), `events_unparsable_lines`, `diagnosis_matches_event_log`, `worker_report_received`, `links_or_special_files` (in `work/` and `lammps_runs/`), whether the run events match the run snapshots (`run_events_match_snapshots`) and the snapshots the hashes logged (`run_snapshots_match_event_hashes`) |
| `processes` | processes stopped after the run: members of the run's sandbox (`sandbox_members_stopped`, `reporting_step_members_stopped`, `sandbox_members_left`), remembered descendants, processes carrying the run's token, processes in the box, and `found_by` |
| `isolation` | whether the kernel sandbox was on, its policy, how the reporting step ran, which checkout the run came from (`checkout`), the `sbcheck` helper's hash, and `server_check` (the described and the recorded GPU job) |
| `versions`, `git` | tool versions (and, since R1 re-check 2, `packages_sha256` over the installed files of the packages a run uses, `lammps_sha256`, `potentials_sha256`); the repository commit and whether `harness/`, `src/` or `env/` had uncommitted changes |

`exit_status` is one of `completed`, `lammps_failed` (the last LAMMPS run did not exit 0), `task_timeout`, `worker_error` (an exception in the agent, or for a hosted model a model-side failure; see `agent_error` and `model_failure`), `worker_crashed`.

`gpu_minutes` is the task's wall time. It is an upper bound on GPU use and is exact only when tasks run one at a time on a server used for nothing else.

## Model configurations (`harness/models/`)

The model is a harness setting and never part of an arm. A configuration is a small JSON file: `provider` (`openai_compatible` or `anthropic`), `base_url`, `model`, `api_key_env` (the *name* of the environment variable that holds the key when `run_task` starts), optional `temperature`, `top_p`, `presence_penalty`, `max_tokens`, `extra_body`, `replies` (below), `supports_seed`, `tiktoken_model` (the name `LammpsAgent` uses for token counting), `health_url` (`true` means `<base origin>/health`, polled once before each task), `server_info_env` (the name of a variable holding a JSON description of the server, recorded as `model.server` and part of `config_hash`) or `server_info_url` (`true` means `<base origin>/mddr/info`, the course forwarder's description, read when `run_task` or `harness.pin` starts), `model_failure_ends_run` (hosted models: a model-side failure ends the run outside the arm), `forwarder_upstream` (what `server_check` expects the forwarder to name), and `price_usd_per_mtok` or `self_hosted`. Keys starting with `_` are comments; the Qwen configuration keeps the source of each sampling value there. `harness/model.py` documents every key and builds the LangChain chat model that `LammpsAgent` takes as `llm`: the provider's class with the reply handling of `harness/replies.py` (`GuardedChatOpenAI`, `GuardedChatAnthropic`). It writes one `llm_call` event per request attempt with its source, so the agent's (including the summary step's) and the hook's requests are counted apart. Reasoning tokens are read where the provider reports them, including the top level of `usage`, where SGLang puts them.

**Reply handling** (`"replies": {"retries": 2, "json": "schema"}`; added 2026-11-27). It is the same in every arm, B0 included. B0's agent is still the upstream class built with constructor arguments only; only the model object it is handed differs, and the same object goes to every arm.
- **Empty reply.** When a reply has no answer text (with thinking on, typically: the token cap was reached while thinking), the request is sent again, up to `retries` more times, with the seed moved by 1000 each time. The same request with the same seed can give the same reply.
- **JSON.** In ursa-ai 0.18.0 exactly three upstream requests are parsed with `json.loads`: author, crash fix and potential choice. Each says "Return your answer **only** as valid JSON" and gives a schema. The agent's model recognises that sentence and the schema. With `json: "schema"` it asks the server for schema-constrained output (`response_format` json_schema, in the request body). Then it checks the reply the way upstream will parse it. If that would fail, it repairs the reply text: it takes the first JSON object, drops text and code fences around it, accepts raw control characters inside strings, and doubles invalid backslash escapes. A reply it cannot repair is retried like an empty one. No other request is touched, and the hook's model does this only through `with_json`.
- **Logging.** Every attempt is its own `llm_call` event, with its tokens, and counts as a request. When the attempts run out, the last reply goes to upstream unchanged, so the run fails as it would have, and the event log says why.
- **Streaming.** `disable_streaming` is set, so every request goes through the logged path.

A configuration without `replies` gets none of this.

- `qwen.json` works: the self-hosted Qwen through this project's tunnel (`env/README.md`). No price; GPU minutes are recorded. Its `model.server` carries the SGLang commit and dirty state, the flags hash and the weights revision of the server that was running. Since 2026-11-27:
  - Thinking stays on.
  - Sampling: temperature 1.0, top_p 0.95, top_k 20, min_p 0, presence_penalty 1.5. These are the model card's general thinking-mode values.
    - The card's precise-coding values (0.6, presence 0) were measured too. With them the model thought until the cap far more often.
    - Before, temperature was unset and the server filled in `generation_config.json`'s values: temperature 1.0, top_p 0.95, top_k 20, with presence 0.
  - `max_tokens` 40000 (16384 before), and `timeout_s` 900.
  - `replies` as above.
- `harness/measure/models/` holds the configurations measured for comparison only:
  - `qwen_nothink.json`: thinking off per request, with the card's non-thinking values;
  - `qwen_think_coding.json`: the card's precise-coding values;
  - `qwen_think_general.json`: `qwen.json` under another name.
- `starter.json` and `standard.json` (2026-11-29): the course API's self-deployed models through their forwarders ("A hosted batch" above). Both are OpenAI-compatible chat completions, as URSA's `ChatOpenAI` uses them.
  - Settings: no sampling value is sent (the course gives no advice, and seed is not a supported parameter, so seeds are repeats). `max_tokens` is 16384 for `starter` and 32768 for `standard`, which reasons first. `replies` is as for Qwen (structured output is listed as supported). `max_retries` is 3, and `model_failure_ends_run` is set.
  - What the API says about the models: the reply's `model` field is just `starter` or `standard`, with no underlying model id. The public list gives `name` (Starter, Standard), `owned_by` (cs2680-starter, cs2680-standard) and `quantization` bf16; a context and maximum output of 131072 (starter) and 262144 (standard); listed prices of 0.01 / 0.04 / 0.0005 (prompt / completion / cache read) for starter and 0.08 / 0.28 / 0.004 for standard, in no stated unit. Supported parameters: `max_tokens`, `stop`, `stream`, `temperature`, `top_p`, and `reasoning_effort` for standard only.
- `claude.PLACEHOLDER.json` is a placeholder for hosted Claude through the course API. `base_url` and `model` are `FILL_ME_IN` on purpose and the harness refuses to load it. Copy it, fill in the values from the Canvas announcement, the provider and the prices.

## Arm CC (unverified)

`harness/cc.py` launches Claude Code headless (`claude --print … --output-format json`) in the same box and sandbox, with the same task text plus instructions to respect the run budget and to leave `diagnosis.json`, the same LAMMPS guard on `PATH`, a fresh configuration directory, and the key and base URL from the model configuration. It gets the key on stdin like the worker, then gives it to Claude Code in `ANTHROPIC_API_KEY`, because that is how Claude Code reads it: in this arm the key is in a process environment by design, so use a key that can be revoked after the run. Its status is taken from the last LAMMPS run in the working directory, not from diagnostic runs elsewhere. The reporting step afterwards is the harness's, as in every arm.

The prompt asks for `diagnosis.json` (was the task broken, which fault family), which tells Claude Code that the given files may be wrong. The `LammpsAgent` arms are told nothing of the kind; in the hook arms that knowledge lives in the hook. This is an open decision for the user.

It has **not been run**: it needs hosted Claude, and the base URL and model ids were not available. Under the read allow list of the R1 re-check, the folder of the `claude` executable is added to the readable folders for this arm; whether Claude Code needs more (a Node installation elsewhere, its own data under the box's `HOME`) is untested. Checked so far: the options it passes exist in Claude Code 2.1.278, and `python -m harness.cc --dry-run <spec.json>` prints the command, environment keys and prompt without error.

## The toy task (`harness/toy/`)

Not part of the suite. `tasks/toy_lj_temperature/` asks for the mean potential energy per atom of a Lennard-Jones liquid at T* = 1.0 and reduced density 0.8; the given script thermostats at T* = 2.0. It exits 0 with no warning. `private/toy_lj_temperature/` holds the correct twin, the fault note and the reference: −5.1122 ε with a seed standard deviation of 0.0011 over five seeds, against −4.326 for the given script. A LAMMPS run takes about 3 seconds on 4 cores. `make_reference.py` recomputes the reference.

## Self-checks

```bash
~/miniconda3/envs/mddr/bin/python -m harness.testing.run_checks
```

113 checks of the hook loop, the guards, the sandbox, the records, the reply handling and the Qwen scripts, on the toy task, in about twelve minutes. Run them alone: they use one folder, `harness/_scratch/checks/`. No real model is needed: `harness/testing/fake_openai.py` stands in where a check needs model replies, and can be scripted to give replies in a given order (empty, malformed JSON). Each check for an R1 finding names it ("R1-5: …"). Every one of those fails when the same checks are run against the harness as reviewed at R1 (`367fdff`); the output of both runs is in `harness/evidence/r1_fixes/`.

The ten checks added on 2026-11-27 are labelled with that date; `--replies-only` runs just those. Two older checks changed meaning the same day, because `src/md_doctor/hooks.py` now exists. They used to run B2 and D1 and expect a load failure; they now check the arm-to-hook mapping and the load failure of an absent module. The R1-7 timeout check now counts only LAMMPS processes in its own box: another session's LAMMPS run, on the same Mac at the same time, made it fail once. The output of the final run of all 54 is `harness/evidence/qwen_reliability/run_checks.txt`.
- The empty-reply and JSON checks have control checks that send the same scripted replies through a configuration without `replies`. Those runs end in upstream's `JSONDecodeError`.
- The template check fails when the template line in `agent.py` is reverted (tried 2026-11-27).

The twenty checks added after the R1 re-check are labelled "R1 re-check N", by the reviewer's finding number, and each does what the reviewer's probe did. Eighteen of them fail when the same checks are run against the harness as it was before the change (`64d4795`). The other two are guards that pass both ways: a 4-rank LAMMPS run still works under the write rules, and the reads a run needs are still allowed. Both outputs are in `harness/evidence/r1_recheck_fixes/`. One older check changed meaning: R1-11 still shows that the server's description is hashed, and a new check shows that its instance fields are not.

The eighteen checks added after R1 re-check 2 are labelled "R1 re-check 2 N" (or "R1 re-check 2, Part 3"), by the reviewer's finding number; `--recheck2-only` runs seventeen of them (the signal check is part of the isolation run). Each does what the reviewer's probe did, at the level the reviewer tested it: LaunchServices, listening ports and terminals at profile level, with every app bundle unregistered afterwards; survivors, the reporting step's process group, links, FIFOs, the partial line and the font cache end to end, through a Python batch driver where the process group matters; the refusals and fingerprints at unit level. All eighteen fail when the same checks are run against the harness as it was before the change (`372fa01`), each on the hole the reviewer found; the only other failure there is R1-1, an artifact of the copy, which has no session archive to deny. The new harness passed 92 of 92 three times in a row. Both outputs are in `harness/evidence/r1_recheck2_fixes/`.

The nine checks added after R1 re-check 3 are labelled "R1 re-check 3 N"; `--recheck3-only` runs just those. Every sweep test acts only on decoys made for it: another run's box in the sandbox root, holding one process sandboxed like a run and one unsandboxed process. A sweep is pointed outside the sandbox root only in the helper's list mode, which signals nothing, so even a broken guard could not kill a process of the user. A pid-hopping process is judged by a heartbeat file, not by `ps` or `pgrep`, which never see one. All nine fail on `3f9bece`; the outputs are in `harness/evidence/r1_recheck3_fixes/`.

The four checks added after R1 re-check 4 are labelled "R1 re-check 4 A" or "B"; `--recheck4-only` runs just those. A: a process of the run dribbling a byte every 3 s into the report socket, end to end; at unit level, 1100 connections from another process and then a worker that holds its own connection open while `stop()` is timed. B: a sandboxed run whose descendant tracker is made to name an unrelated decoy's pid (the moment a reused pid would give), end to end through `run_task` itself; at unit level, the tracker without the sandbox given a remembered pid that is now another process. The real pid wrap (about 100,000 forks) is not repeated; the checks put the reused pid in directly. All four fail on `26c6df7`; the outputs are in `harness/evidence/r1_recheck4_fixes/`.

The five checks of the course-API path (2026-11-29) are labelled "hosted path"; `--hosted-only` runs just those. They never reach the course API: the forwarder is pointed at the fake server on loopback with a stand-in key file (its `--upstream` accepts only the course API or a loopback stand-in). They cover what the forwarder passes on and refuses, and that the upstream sees the key and never the token; B0 and B1 through the forwarder in the kernel sandbox, with no key or token in any file of the run; a 429 that ends the run outside the arm although the hook swallowed it; the Qwen configuration unchanged; and the box's network for both hosted profiles, from inside. Two more (2026-11-30, labelled "unlisted models") cover `forward_hosted.py`: its required and refused fields, a 502 for an empty or content-filtered reply, and B0 through it priced in USD; and a run whose replies come back empty, which ends as a model failure. One more (2026-11-30, "hosted configurations", `--configs-only`, no LAMMPS) checks every hosted configuration against `env/course/ports.sh` and builds each request payload as the harness does, to show none sends a field its forwarder refuses.
## Reproducing the gate

```bash
bash env/smoke/run_smoke.sh                                   # LAMMPS against its reference logs
P=~/miniconda3/envs/mddr/bin/python
$P -m harness.testing.run_checks                              # the harness, no model needed
bash reviews/r1/run_probes.sh                                 # the reviewer's probes, no model needed
bash env/qwen/submit.sh && bash env/qwen/start_server.sh && bash env/qwen/tunnel.sh
source env/qwen/env.sh
python3 env/qwen/verify_endpoint.py                           # the model path answers
T=harness/toy/tasks/toy_lj_temperature
$P -m harness.run_task --arm B0 --task $T --out harness/_scratch/toy_B0 --model harness/models/qwen.json
$P -m harness.run_task --arm B1 --task $T --out harness/_scratch/toy_B1 --model harness/models/qwen.json
bash reviews/r1/run_probes.sh live                            # the reviewer's live probes
bash env/qwen/teardown.sh
```

`harness/evidence/r1/` summarizes the runs made for gate R1; `harness/evidence/r1_fixes/` those made after the fixes; `harness/evidence/qwen_reliability/` the measurement of 2026-11-27.

## Changes after R1

By finding number in `reviews/R1.md`.

| # | Finding | What changed |
|---|---|---|
| 1 | Sandbox denied reads only; rename escaped; network and `~/.ssh` open | Writes denied to the home directory, session scratch and other boxes, with the run allowed back; reads denied also for `~/.ssh`, `harness/_scratch`, session scratch, other boxes and `suite/` except the task's public folder; outbound network limited to the model port and a PMIx port pool (MPI moved to shared memory and a guard-chosen port). Checks: R1-1 (6) |
| 3 | `given/` and the event log could be rewritten | `changed` against pre-run hashes held in memory; `given/`, `bin/`, `spec.json`, `sandbox.sb` read-only; event log append-only with flag changes denied; `records` in the manifest. Checks: R1-3 (2) |
| 4 | Guard bypassed by stdin, exported real paths, `MDDR_GUARD_ACTIVE` | Per-run `bin/` with a read-only `guard.json`; every launch counted, stdin included; `mpiexec` guarded; ranks get the real `lmp` from the guard, so there is no nested call to mark; no guard setting or real path in the environment. Check: R1-4 |
| 5 | `can_rerun` stale after diagnostic runs | Budget rechecked after `verify()`; a revision that cannot be run is not written and is recorded as unresolved with the reason. Check: R1-5 |
| 6 | Diagnosis written only on accept | Written after every round. Check: R1-6 |
| 7 | `answer.json` carried no run status | `exit_status` and `last_lammps_returncode` in `answer.json` (schema `mddr.answer/2`); leftover processes stopped before the reporting step. Checks: R1-7 (2) |
| 9 | Key readable from the kernel's process records | `run_task` re-executes itself without the key and hands it to the agent on a pipe; README corrected; remaining cases listed under Guards. Check: R1-9 (plus one that already held at R1, kept as a guard) |
| 10 | `hook_source_hash` covered a few file types | Every file under `src/` except caches, listed with hashes in `hook_source`; other hooks identified by their module file. Checks: R1-10 (2) |
| 11 | Qwen server not recorded | `model.server`: SGLang commit and dirty files, flags hash, `engine.json`, weights revision, course script hashes; part of `config_hash`. Check: R1-11 (live: see `env/README.md`) |
| 12 | Hook and agent tokens not told apart; reasoning tokens 0 | Separate model object for the hook, `source` on every request, `tokens.by_source`, `verify_start` events; reasoning tokens read from the top level of `usage`. Check: R1-12 |
| 13 | Idle watchdog could end the server in a model-free batch | `/health` polled before every task (`model_health`); `env/qwen/keepalive.sh` for other work. Check: R1-13 |
| 14 | Same remote port as other work; server not identified | Server on remote port 30030; trusted only with this job's start marker on this job's node. Check: R1-14 |
| 15 | `teardown.sh` did not run `cleanup.sh` | Teardown stops this project's server (port 30030 only), runs the course's `cleanup.sh`, then cancels. Check: R1-15 |
| 17 | Parity self-check could not fail | Replaced by `agent_config` from the built agents, compared across B0, B1 and B1 with another hook, with a control that differs. Checks: R1-17 (3) |
| 18 | Missing `analyze.py` not refused | Refused at load. Check: R1-18 |
| 19 | Support files in subfolders named wrongly | Task folders must be flat; refused at load otherwise. Check: R1-19 |
| 20 | Working directory first on the worker's import path | Worker started with `python -P`; the task folder is searched last, for `--hook` modules only. Check: R1-20 |
| 21 | `task_id` in the hook context; no time information | `task_id` removed; `seconds_left` and `lammps_timeout_s` added; diagnostic runs can copy named files, and what they get is documented. Check: R1-21 |
| 2 (cluster) | Server log held the key | Both cluster logs written through a filter that replaces the key; the scripts show log lines only through a filter that drops argument lines; my log from before the fix redacted in place. Check: R1-2 |
| 22 | Arm CC status from any LAMMPS run | Taken from the last run in the working directory (incidental to finding 7) |
| hook notes | | Working directory hashed around each `verify()`; unrequested changes recorded |

Not changed: 8 (the scorer and the plan handle it), 16 (`requirements.lock` without hashes), 23 to 25, and arm CC's prompt wording (open for the user).

## Changes on 2026-11-27: the Qwen model path, and the hook's view of the crash-fix loop

Requested by the planner after the suite builder's harvest. Of 68 from-scratch `LammpsAgent` runs through Qwen, about half never reached LAMMPS: empty replies with thinking on, malformed JSON with thinking off.

| What | Change |
|---|---|
| Empty reply | Retried up to 2 more times, with a new seed each time; every attempt logged and counted (`harness/replies.py`) |
| JSON where upstream parses it | Upstream's three JSON requests get schema-constrained output from the server. A reply upstream could not parse is repaired, or else retried. Hooks get this only through `ctx.llm.with_json(schema)` |
| Token cap | 40000 (was 16384); `timeout_s` 900 (was 600) |
| Sampling | Set explicitly in `qwen.json` from the model card, with sources: temperature 1.0, top_p 0.95, top_k 20, min_p 0, presence 1.5 (was: server defaults, the same except presence 0) |
| Thinking | Kept on |
| Manifest | `tokens.retries`, `empty_replies`, `json_repaired`, `json_invalid`; each `llm_call` event has `attempt`, `retry`, `outcome`, `finish_reason`, `seed`, `json_request` |
| Hook context | `revision_files`, `crash_fixes_since_revision`, `script_from_crash_fix` (added fields, with defaults) |
| Crash fix after a revision | The template is the hook's script (difference 5) |
| `env/ursa_example/run_example.py` | Repaired: it had been broken by the R1 fix pass |

Everything is client-side; the server and its flags are unchanged.

Measured on 15 runs per configuration (`harness/evidence/qwen_reliability/README.md`):
- Runs lost to a reply went from 3 (thinking on) and 2 (thinking off) to 0.
- With the final settings, 2 of 69 requests needed a retry, and 5 more needed more than the old cap.
- The remaining failures are LAMMPS errors in the model's scripts.

Checks: the ten labelled 2026-11-27 (see Self-checks).

## Changes after the R1 re-check

By finding number in `reviews/R1-recheck.md` (commit 03c1011). **Runs made before this change and after it must not be pooled**: the sandbox, the reporting step, the model adapter's retries, `config_hash` and the run ids all changed. "Arms" says whether a change can alter what any arm does, or only what a run can reach.

| # | Finding | What changed | Arms | Check |
|---|---|---|---|---|
| 1 | A run could write outside the home folder (`/opt/homebrew/bin`, `/private/tmp`, the user's temp folder) | Writes denied everywhere; allowed back: the box, a few `/dev` nodes, and the listed files and folders of the run directory. MPI's shared-memory files land in the box's `TMPDIR` (a 4-rank run works under the rule) | reach only; same for every arm | R1 re-check 1 (2) |
| 2 | Moving the run folder undid the protection of the event log and `given/`; a budget of 2 let 4 runs through | The run directory and everything in it except the listed agent files are unwritable, so it cannot be moved and nothing can be added; the event log allows data appends only. The guard counts `lammps_run_start` events, written under a lock before each run, so the count can only grow and two simultaneous launches cannot share the last run. Snapshots are checked against the logged hashes | reach only; the budget means the same | R1 re-check 2 (3) |
| 3 | The final `analyze.py` could forge the hook's diagnosis and empty the event log | The event log and the diagnosis are read (and the log hashed) before the reporting step; `analyze.py` runs on a copy in a box of its own, under a profile with no run directory and no network; the log's append-only flag is cleared only after the step; `records.events_unchanged_by_reporting_step`, `records.diagnosis_matches_event_log` | reach only: the same analysis on the same files, so the same value (the toy gives −4.3248995 as before) | R1 re-check 3 |
| 4 | Two runs of one task, arm and seed in the same second shared a box | Run ids end in a random suffix (`…__20261127T052541__144351`); `make_sandbox` creates the box with `mkdir` and never deletes or reuses one, so a clash is an error | none | R1 re-check 4 (2) |
| 5 | Credentials readable from inside a run | `run_task` restarts itself with an allow-listed environment (credential-like names never kept); the agent's environment is built from scratch; other processes' records are unreadable in the sandbox (two rules together; see Guards). Batches are to start from `env -i` (The one command). Keys were not moved, rotated or printed | reach only | R1 re-check 5 |
| 6 | A process started in a run outlived it | Descendants tracked while the run goes; a per-run token in every process's environment; all stopped at the end and when `run_task` is stopped by a signal; counted in `processes` | reach only | R1 re-check 6 (2) |
| 7 | Files the agent does not need were readable | Reads are an allow list: system folders, the conda environment, `harness/` (minus `_scratch`, `evidence`, `measure`), `src/`, the potentials library, the box, the run directory, the task's public folder. The harness is imported through `<run dir>/pylib/harness` | reach only, if no arm's code reads outside those folders; B0 and B1 do not (self-checks). The implementer's hooks were not run in this pass: a B2 or D1 hook that reads a file outside `src/` would now fail | R1 re-check 7 (2) |
| 8 | `config_hash` changed with every GPU job and with any new `.py` under `harness/`; nothing refused a mixed batch | The server description's instance fields (`job_id`, `node`, `recorded`, `remote_port`, paths) stay in the manifest but out of the hash; `harness/measure/` is out of the hash, like `testing/`; `--expect-config-hash`, `--expect-hook-hash` and `--require-clean` refuse to start on a mismatch; `config_changed_during_run` from a second hash at the end | none | R1 re-check 8 (4) |
| 9 | The deny list protected only the checkout it ran from | No longer a deny list: nothing outside the allow list is readable, wherever the checkout is, so a copy cannot read the main tree. `isolation.checkout` records the project root and whether it is a linked worktree | none | R1 re-check 9 |
| 10 | The OpenAI client's own retries were invisible | The client is built with `max_retries` 0; `harness/replies.py` retries transport failures (timeout, connection, HTTP 408/409/429/5xx) up to the configuration's `max_retries`, logging each attempt; `llm_request_start` before every attempt; `tokens.transport_errors`, `requests_started`, `cut_off` | every arm alike: the same number of attempts as before, now counted. `agent_config.hash` changes (the client's `max_retries` is 0) | R1 re-check 10 (2) |
| 11 | LAMMPS can run uncounted by absolute path or the Python module | Not changed. Needed: a launcher outside the sandbox (`run_task` itself, reached over a pipe or socket) as the only way to start LAMMPS, with the real executables and `liblammps` unreadable to the agent; or, for detection only, compare `log.lammps` files left in the box with the counted runs. Not blocking for the `LammpsAgent` arms, which always go through `mpirun_cmd` | – | – |
| 12 | The hosted rule is "port 443 on any address, plus DNS" | Superseded on 2026-11-29: hosted models are reached through a forwarder on loopback ("A hosted batch"), so no profile uses the hosted rule. Before that: not changed. The profile language accepts only `*` or `localhost` as a host, so the rule cannot be pinned to the API's addresses. Needed before a hosted run: a small forwarding proxy started by `run_task` outside the sandbox on a loopback port, which accepts only `CONNECT` to the API host; the agent gets `HTTPS_PROXY` and the profile allows only that loopback port | – | – |
| 13 (minor) | PMIx pool shared by concurrent runs; signals to the user's processes; `sandbox-exec` deprecated; self-checks share one folder | Not changed. The signal rules tried either stopped the guard from killing its own LAMMPS group or did not block outside processes. The self-checks still use `harness/_scratch/checks/` (run them one at a time) | – | – |

Also in this pass: the URSA example's own profile (`env/ursa_example/run_example.py`) adds read access to its folder and the project root's listing, which the allow list needs.

Left for the user, not done here: moving `CS2680_API_KEY` out of the login session's environment, rotating keys, and running the agent as a separate macOS user or in a VM (the only ways to stop other processes' records being readable outside a run).

## Changes after R1 re-check 2

By finding number in `reviews/R1-recheck-2.md` (commit c47b997). **Runs made before this change and after it must not be pooled**: the profile, the end-of-run sweep, how the worker reports, the event log's line format and `config_hash` all changed. "Arms" says whether a change can alter what any arm does, or only what a run can reach. Each check fails on the harness as it was before (`372fa01`); see "Self-checks".

| # | Finding | What changed | Arms | Check |
|---|---|---|---|---|
| 1 | A run could start an unsandboxed program by `open`-ing an app bundle it wrote | The profile denies the LaunchServices Mach services (`com.apple.coreservices.*`, `com.apple.lsd.*`) and Apple Events: the reviewer's rule, in every profile the harness builds (agent, reporting step, rerun, font cache) | reach only. Python with numpy, scipy and matplotlib and 4-rank LAMMPS work under it (reviewer, and the self-checks); B0, B1 and B2 complete on the toy task with −4.3248995 | R1 re-check 2 1 |
| 2 | Processes outlived the run (a double fork with an empty environment and `cd /`; anything the final `analyze.py` started) and then rewrote `worker_result.json`, the diagnosis and the event log | Every process in the run's sandbox is found by asking the kernel (`env/sbcheck/sbcheck`, built by `env/sbcheck/build.sh`; its absence is a refusal to start, not a skipped sweep) and killed after the agent phase, before anything is read; again for the reporting step's box; on SIGTERM, SIGINT or SIGHUP; and in `harness.rerun`. The event log keeps its append-only flag until the manifest is written; `records.events_sha256`. The worker's status and the hook's statement no longer travel in files (finding 4) | reach only: runs after the agent ends | R1 re-check 2 2 (4) |
| 3 | The final `analyze.py` could read the batch driver's starting environment (same process group) | `start_new_session=True` for the final `analyze.py` (`report.run_analysis`, which the hook's in-run analysis also uses), and for `harness.rerun`'s LAMMPS and `analyze.py`. A timed-out `analyze.py` is killed with its whole session | reach only: the same analysis, so the same value | R1 re-check 2 3 (2) |
| 4 | The harness followed links the run made, and read `work/diagnosis.json` for B0 | The worker sends its status and the hook's statement on a pipe only it holds (passed to it alone, close-on-exec at once; `harness/events.py`), and `run_task` writes `worker_result.json` and `hook_diagnosis.json` itself after the run. `diagnosis.json` is read only for arm CC, and only as a plain file (`O_NOFOLLOW`, at most 1 MB). The harness reads, hashes and copies only plain files (`harness/records.py`: `read_regular`, `regular_file`, `copy_tree_plain`); links and FIFOs are listed in `records.links_or_special_files`. Found in passing: `.lammps_pgid` (writable by the run) made `run_task` SIGKILL whatever process group it named; now only a group the run's own process leads is signalled. The worker's own digest of the working directory records a link by its target instead of reading through it (a link out of the box made that read fail) | B0: a `diagnosis.json` in its working directory no longer becomes its statement. Hook arms: the same statement, by another route. Otherwise reach only | R1 re-check 2 4 (4) |
| 5 | Signals reached every process of the user | `(deny signal)` then `(allow signal (target same-sandbox))`: the reviewer's tested rule | reach only: the guard still stops LAMMPS at its limit (R1-7 check) | R1 re-check 2 5 |
| 6 (minor) | Any process of the run can append events; a line without its newline hid the next event | Every writer (the event log, the guard) starts each line with a newline; blank lines are skipped; `records.events_unparsable_lines`. That any process of the run can append is stated under Known limits (an outside writer is needed before arm CC) | none; readers of `events.jsonl` must skip blank lines | R1 re-check 2 6 |
| 7 (minor) | `--require-clean` passed without a git repository | It refuses when no commit can be read | none | R1 re-check 2 7 |
| 8 / Part 3 | `config_hash` missed installed package files, unlisted packages (`openai`, `httpx`, …), LAMMPS rebuilds and a stale server description | `versions` adds `openai`, `httpx`, `httpcore`, `tiktoken`, `pydantic`, `pydantic-core`, `scipy`, `pandas`, `matplotlib` and every installed `langchain*`/`langgraph*` distribution; `packages_sha256` hashes every installed `.py`/`.so` of those; `lammps_sha256` the `lmp` binary and `liblammps`; `potentials_sha256` the potentials library. All of `versions` except platform and CPU count is in `config_hash`, recomputed at the end for `config_changed_during_run`. `isolation.server_check` compares the server description's job id with `env/qwen/.state/job`; `--require-clean` refuses a mismatch or a missing description. `python -m harness.pin` prints the hashes to pin; the launch line is under "Starting a batch". Adds about 2.5 s at the start and at the end of each run | every arm alike: `config_hash` changes | R1 re-check 2, Part 3 (2) |
| 9 (minor) | The shared matplotlib font cache carried a file from one run to the next | The cache (`<sandbox root>/_fontcache`, not the old `_mplconfig`) is built once by a process the harness starts for that alone, under a profile like a run's; only files named `fontlist-v<N>.json` are copied into each box; nothing goes from a box back into the cache | none | R1 re-check 2 9 |
| 10 (minor) | A run could open the user's terminals for writing, and listen on the model's port | `/dev/ttys*` removed from the writable nodes (`/dev/tty` stays); `(deny network-bind (local ip "*:<model port>"))`, the reviewer's per-port rule (a blanket rule breaks MPI); `metric_extra` capped at 16 KB of JSON | reach only | R1 re-check 2 10 (2) |
| README | "only the parent's record readable", "a system program", "B0 has no way to say it" | Corrected in "Guards"; the survivor limit is gone; `diagnosis.json` is no longer read for B0 | – | – |

Not changed:
- **11 and 12** stay deferred, with the limits stated under "Changes after the R1 re-check" and "Known limits". They are acceptable for Qwen with the `LammpsAgent` arms, per the reviewer. 12 must be fixed before any hosted or CC run.
- **Any process of the run can append events** (finding 6). Stated as a limit. An event writer outside the sandbox, reached over a pipe, is needed before arm CC.
- **The PMIx port pool** shared by concurrent runs. Run one task at a time, or accept it as a stated limit.
- **`ctx.runs_used` is a snapshot** taken when the round starts. Not new; `ctx.run_extra_lammps` reports refusals correctly.
- **`src/` is readable for B0 and B1.** It holds no suite data. Narrowing it to the hook arms would need the arm in `policy()`.

Keys, a separate macOS user or a VM: left to the user. `PLAN.md` records the decision of 2026-11-27: the course key moves out of the login environment into a file, no key is rotated, and a separate user or VM is considered only before hosted-model runs. Such a user would close findings 1, 2 and 5 as a class.

## Changes after R1 re-check 3

By finding number in `reviews/R1-recheck-3.md`. **Runs made before this change and after it must not be pooled**: the profile, the end-of-run sweep, the worker's report channel and `config_hash` (the helper's hash) changed. "Arms" says whether a change can alter what any arm does, or only what a run can reach. Each check fails on the harness as it was before (`3f9bece`); see "Self-checks".

| # | Finding | What changed | Arms | Check |
|---|---|---|---|---|
| 1 | A run could replace its box with a link; the sweeps then acted on the link's target (other runs' processes; with `/usr/lib`, every process of the user) and its files were submitted | The profile denies removing, renaming or changing the mode, owner or flags of the box, its folders and the run directory's writable folders; everything inside stays writable. This differs from the reviewer's tested rule ("writes only below the folders"), which also made `access(folder, W_OK)` false, so matplotlib refused `MPLCONFIGDIR` in every run. The box's device and inode are recorded; before any sweep or read the harness checks it, and records `box_replaced` (removing a link without following it) if it ever is not. The helper and the Python sweeps refuse any path that is not the recorded box directly inside the sandbox root next to `_sentinel`; `lsof +D` gets only a checked path | reach only. B0, B1, B2 and D1 complete with −4.3248995 under it | R1 re-check 3 1 (2) |
| 2 | A process changing its pid every few milliseconds outlived the run; a fork of the worker reported for it after it died | `env/sbcheck/sbsweep stop` lists processes in C (`proc_listallpids`, nothing forked), sends SIGSTOP to each member as it finds it, and SIGKILLs them once three passes find nothing new: the reviewer's `sbstop` method, with the guards above. The worker's report now comes on a Unix socket, and `run_task` keeps only messages whose sender the kernel names as the worker process (`LOCAL_PEERPID`). The report must also agree with the worker's exit status, and a worker that exits without one is `worker_crashed`. Under the sandbox `.lammps_pgid` is no longer used at all (the reviewer's residue: a reused pid) | reach only | R1 re-check 3 2 (4) |
| 3 | The sweep failed open: a failing or silent helper, or no free process slot, read as "no process left" | `SweepError` for every such case (missing helper, exit status other than 0 or 1, no or bad output, killed, refused, cannot start); three tries, then the run is `sweep_failed`, `processes.sweep_error` says why, `run_task` exits 1. `harness.rerun` reports `sweep_error` and exits 1 | none | R1 re-check 3 3 |
| minor | `--require-clean` with no recorded job; the helper's hash compared with nothing; the font cache never built (`fontlist-v3.11.0.json`); the font-cache builder wrote into its box root | `--require-clean` refuses a self-hosted model when `env/qwen/.state/job` is missing; `versions.sbcheck_sha256` is in `config_hash`; the cache pattern accepts `fontlist-v3.11.0.json` and the builder uses a box like a run's | `config_hash` changes for all arms alike | R1 re-check 3 (3) |

Not changed:
- **The reviewer's backstop accident** (iCloud and Google Drive agents killed by a sweep with a run folder in `~/Documents` as its marker) is a review-tool matter. The harness's helper cannot be pointed at such a folder (finding 1's guards); a self-check shows that a sweep pointed outside the sandbox root, or at a box that is not the recorded one, raises and kills nothing.
- **What no sweep can prevent:** a process alive when the agent ends can change files in the moment before the sweep. The scorer's rerun (`reproduces`) catches a changed value.
- **Findings 11 and 12, the event log and the PMIx pool** stay as stated under "Known limits". The reviewer's conditions for counting are in the pre-pooling checklist (Starting a batch). Doing that checklist in code is the scorer's or the analysis's job.

## Changes after R1 re-check 4

By finding letter in `reviews/R1-recheck-4.md`. Neither finding could raise a score. **Runs made before this change and after it must not be pooled**: the harness code changed, so `config_hash` changed. This code is replaced when the runs move into containers; it was kept to the few lines the reviewer proposed.

| # | Finding | What changed | Arms | Check |
|---|---|---|---|---|
| A | One connection to the report socket held `run_task` for as long as its sender liked (a byte every 3 s); the worker's own report then timed out and the run ended `worker_crashed`; `--task-timeout` did not help, because the timeout path also waited in `reader.stop()`. 1000 connections used up the connection limit, so the worker's report was then closed unread | `ResultServer` is started with the worker's pid and asks every connection's sender first; a connection from any other process is closed at once, unread, and counted in `records.worker_report_rejected_messages`. The connection limit is gone (a refused connection costs nothing). A worker connection gets 10 s in all, not per read. `stop()` gives the server thread at most 5 s for what is already waiting, joins it with a time limit, and closes the socket; it no longer waits on a lock. `send_result` tries a refused connection again for up to 30 s (a full listen queue). So while the worker runs, the task limit (`proc.wait(timeout=task_timeout_s)`) applies whatever the socket does, and after it the socket adds at most about 5 s (15 s as a last limit) | none: the worker's report is read as before | R1 re-check 4 A (2) |
| B | After the sandbox sweep, `run_task` sent SIGTERM and SIGKILL to every pid the descendant tracker remembered that was alive with the same command name. A run can recycle every pid in about 20 s, so that list could name an unrelated process of the user | With the kernel sandbox the tracker is not started at all: the stop-first membership sweep stops every process of the run, and `processes.descendants_stopped` is 0. Without the sandbox (dev runs only, never counted) the tracker records each process's parent and start time to the microsecond (from the kernel, `proc_pidinfo`) and signals a pid, or a process group by its leader, only while it is still that same process. The same holds on the path where `run_task` is stopped by a signal | none: in a sandboxed run the processes the tracker would have stopped are stopped by the sweep | R1 re-check 4 B (2) |
| found while testing A | With A fixed, the older check R1-7 failed 3 of 3 times: a run stopped at the task limit no longer recorded its interrupted LAMMPS run. The guard, sent SIGTERM with the agent's group, needs up to 10 s to take LAMMPS down and write that record; the stop-first sweep froze it first. Before, the old `stop()` happened to hang for about 40 s on the timeout path, which gave the guard that time (on `26c6df7` the same run took 54 s) | In a timed-out sandboxed run only, the harness waits up to 15 s for the run's processes to end (sandbox membership, list mode) before the stop-first sweep. Such a run is `task_timeout`, never counted | records of a `task_timeout` run only | R1-7 (3 of 3 after the change) |

What was tested and what was not:
- **Tested:** the four new self-checks (all pass on this commit; all fail on `26c6df7`); the full 105 self-checks on this commit, alone (no other harness process ran): the first full run, before the timeout wait above, failed only R1-7, and the second passed 105 of 105; B0, B1, B2 and D1 once each end to end on the toy task with the fake server and a fake key: all `completed`, −4.3248995, one `config_hash`, hook hashes as at re-check 4 (B1 `98e44452…`, B2 and D1 `78f13282…`), 0 rejected connections, `descendants_stopped` 0, the fake key in no file; a sandboxed B1 run with a dribbling connection completes in about 10 s, where it took 134 s on `26c6df7` and lost the report.
- **Not tested:** a real pid wrap against the tracker (the checks give it the reused pid directly); a connection to one run's socket from another run (condition 2 rules out concurrent runs); the launch line in zsh (unchanged since re-check 3); the suite tasks or the Qwen server. No fifth review round is planned for these two fixes.

## Changes on 2026-11-29: the course API's `starter` and `standard` models

For the replications on the course API (`PLAN.md`, section 8). Nothing in `src/` or `suite/` changed, and nothing was installed. How a batch uses it: "A hosted batch" under "Starting a batch".

| What | Change | Arms |
|---|---|---|
| The network path | One forwarder per hosted model (`env/course/forward.py`; `starter` on 30040, `standard` on 30041), outside every box, holds the course key and sends only to `https://api.cs2680.com/v1`. A run's profile allows its model's loopback port and nothing else; the profile code is unchanged, since a loopback base URL already gave that. The worker holds a per-start client token, not the key | none: the model object is built as before, with another base URL and key |
| Model configurations | `harness/models/starter.json`, `harness/models/standard.json` | – |
| `model.server` for a hosted model | read from the forwarder (`server_info_url`) when `run_task` and `harness.pin` start, and again at the end of a run; part of `config_hash`. `server_check` checks that it names the configured model and upstream, and `--require-clean` refuses otherwise | none |
| Model-side failures | with `model_failure_ends_run` (hosted configurations only), a request that fails for good on the model's side ends the run as `worker_error` with `model_failure` set, and no later request is sent (`harness/replies.py`, item 6; `harness/worker.py`) | outcome of such runs only: outside the arm, instead of whatever the agent or hook made of the error |
| Costs | `cost.usd` null with a note, and `cost.listed_pricing`, for a hosted model | none |
| The Qwen path | unchanged: `qwen.json` has none of the new keys, so its reply policy, server description, `server_check`, manifest fields and cost note are as before. Its `config_hash` changes only because the harness source changed | none |

`config_hash` (default settings, this commit; the hook hashes are unchanged, B1 `98e44452…`, B2 and D1 `f510bdc4…`):
- Qwen, with the server description of job 23882 (the test run's server): `19efb076c984…`. It was `1ad5d3555e16` at `b356866`, and the committed harness still reproduces that value from the same description. A new GPU job changes it, as before.
- `starter` through its forwarder: `6f065f2df078…`.
- `standard` through its forwarder: `37b38999c1ee…`.

What was tested (outputs in `harness/evidence/hosted_2026-11-29/`):
- **The self-checks:** 110 of 110 (with the five new "hosted path" checks), before the split into one forwarder per model; after it, the five hosted checks again (5 of 5). The harness code outside `testing/` did not change after the full run.
- **The toy task on each model** (B0, B1, B2, D1, one run each, through the launch line above in zsh, in the kernel sandbox):
  - `starter`: all four `completed`. B0 −4.3522845, B1 −4.3248995, B2 and D1 −4.3248995: both declared the script broken, and neither revision was applied. 8 requests, all answered, about 1 s each; 21168 input and 2616 output tokens in all.
  - `standard`: all four `completed`. B0 −5.1124035; B2 and D1 −5.1116165 (the toy's correct value is −5.1122): both found the thermostat and revised once. 6 requests answered, 1 to 5.5 s each; 20248 input and 1386 output tokens in all. The first try at these runs failed: `standard` answered every request with 503 for a few minutes, and each run ended `worker_error` with `model_failure` set, as designed.
  - **Replies:** every JSON request of the base agent came back usable with schema-constrained output, none repaired or retried; the hooks' replies were read. No reasoning tokens are reported for either model.
  - **Counts:** the token counts in the manifests equal the forwarders' own counts of the API's `usage`, to the token.
- **Key and token:** neither the course key nor either token was found in any file of the toy runs, the self-check runs, the forwarder state, the sandbox root, the evidence or `harness/`, `env/` or `tools/` (2025 files). They were not in the command line or environment of any process of the user during the runs (`ps -E`, polled every 0.5 s). The session archive was scanned too.
- **Not tested:** a dev or test task on either model; rate limits or a budget cap (none was hit or published); a run longer than the toy's; `expert` (not configured; both forwarders refuse it); the Claude Code arm.

## Changes on 2026-11-30: the Claude 5.5 models on the course API

`claude-haiku-5.5`, `claude-sonnet-5.5` and `claude-opus-5.5`, the same service and key as `standard`, for batches on those models. No harness code changed: `harness/*.py` and `env/course/forward.py` are byte for byte as at `31ce2420`, so every existing pin holds. Recomputed: `standard` `37b38999c1ee` (through its forwarder, started with the changed `start.sh`); Qwen `19efb076c984` (from job 23882's description).

**The study's rule (planner, on the user's word, 2026-11-30): each model as the service serves it by default.** No sampling setting and no reasoning effort is sent. A first version sent `reasoning_effort` `medium`; it was taken out before any batch, and the toy runs were repeated without it.

| What | Change |
|---|---|
| `env/course/forward_hosted.py` | a copy of `forward.py` for models the public list does not describe (these ids are not in it, so `forward.py` would refuse to start). Differences: the model is described by the forwarder's own arguments (`model_description` in `/mddr/info`: id, required and refused fields); it refuses the `--refuse-fields` (here `temperature`, `top_p`, `top_k`, `seed`, `reasoning_effort`); it can require `--require-field` values (none is used); it turns an HTTP 200 reply with no usable answer into 502; its start check is shaped like a run's requests |
| `env/course/ports.sh`, `start.sh`, `stop.sh`, `env.sh` | the three models (ports 30042 to 30044), the script and arguments per model; `starter` and `standard` start exactly as before |
| `harness/models/claude-*.json` | one configuration per model: no sampling value and no reasoning effort, `supports_seed` false, `max_tokens` 32768, `timeout_s` 600, `max_retries` 3, `replies` as for `standard`, prices in `price_usd_per_mtok` |

What the probes showed (2026-11-30, small requests, through the router):
- **Sampling.** `temperature`, `top_p` and `seed` were each accepted with HTTP 200 by all three models, against Anthropic's documentation for Opus and Sonnet 5.5, and changed nothing visible. The router seems to drop them. The harness sends none, and the forwarder refuses them. There is no seed, so the three seeds of a task are repeats.
- **Reasoning effort.** None is sent, so the service default applies; **which level is not verified**. Anthropic's documentation gives medium for Opus and Haiku 5.5 and high for Sonnet 5.5; whether the router passes the provider default through is not known.
  - A reply without the field reports no reasoning tokens. `usage` has only `prompt_tokens`, `completion_tokens` and `total_tokens`, and the response names no effort.
  - With `reasoning_effort` (`medium`, `high` or an invalid value), a `reasoning` object or an Anthropic `thinking` block, the replies and counts were the same. Haiku's toy replies with and without `medium` were identical token for token.
  - So any reasoning would be inside `completion_tokens`, and none showed.
- **Structured replies.** A bare request with `response_format` (`json_schema` or `json_object`) got the JSON object inside a ```` ```json ```` fence, so the schema is not enforced and no forced tool choice is used. The harness's own mode (`json: schema`) works on the toy task: the base agent's JSON request came back usable as it was (outcome `ok`, no repair, no retry), for all three models. The repair step would remove a fence.
- **The reply's `model` field** is exactly the requested id (`claude-haiku-5.5`, `claude-sonnet-5.5`, `claude-opus-5.5`). The forwarder records it as `reply_model` in `model.server`.
- **Finish reasons.**
  - A reply cut off at `max_tokens` arrives as `finish_reason` `length` with the text so far. The harness logs it, retries a JSON request whose cut-off reply cannot be read, and passes a cut-off plain reply on as it came, as for Qwen. The cap is 32768, and no toy reply came near it.
  - No refusal could be provoked with a harmless request. An empty reply, or a `content_filter` or `refusal` finish, would have reached the harness as an empty answer: the harness would retry it twice and then hand it on. The forwarder now turns it into 502, so it ends the run as a model failure. The self-checks show this with a stand-in upstream.
- **Limits.** All three took `max_tokens` 32768. No rate limit was hit (one request at a time). The API reports no cache figures for these models, so every prompt token is priced as uncached.

`config_hash` (default settings; hook hashes B1 `98e44452…`, B2 and D1 `f510bdc4…`, with `src/` at `0d5ff4ec`, the frozen v1.4 state):
- `claude-haiku-5.5`: `0955aad29c20…`
- `claude-sonnet-5.5`: `4a019796fefe…`
- `claude-opus-5.5`: `17611302d5cf…`

**Toy task without a reasoning effort** (the request shape the batches send; through the launch line in zsh, kernel sandbox, `src/` at `0d5ff4ec`; outputs in `harness/evidence/hosted_claude_2026-11-30/`):

| Model | B0 | D1 | Requests | Cost |
|---|---|---|---|---|
| `claude-haiku-5.5` | completed, −4.3249 | completed, −5.1116, thermostat found, 1 revision | 3, 1.5 to 5.5 s | $0.0007 |
| `claude-sonnet-5.5` | completed, −5.1150 | completed, −5.1116, thermostat found, 1 revision | 3, 2.2 to 8.9 s | $0.0135 |
| `claude-opus-5.5` | completed, −5.1116 | completed, −5.1116, thermostat found, 1 revision | 3, 2.5 to 8.6 s | $0.0269 |

These runs were made with the committed files (the pins above). An earlier set of the same six runs, without the effort field but before a comment fix in `forward_hosted.py` (which changed its hash), gave the same outcomes, except Haiku's B0 at −0.0102: B0's value varies between repeats.

- **The earlier runs with `medium`** (B0, B1, B2 and D1 on Haiku; B0, B2 and D1 on Sonnet and Opus) also all completed, and B2 repaired the toy on each model. They are kept in the evidence, marked as made with `medium`.
- Every reply was usable on the first try. The manifests' token counts equal the forwarders' own counts, request for request.
- Neither the key nor any token was in any file of the runs, the forwarder state, the sandbox root, `harness/`, `env/` or `tools/`. Neither was in any process's command line or environment during the runs.
- The probes and all toy runs together cost about $0.25.

**Not verified:**
- which reasoning level the service applies by default;
- a real refusal or content-filter reply;
- the API's rate limits and the budget cap;
- a task longer than the toy's;
- B1 and B2 without the effort field (B1 makes no model call on the toy task; B2's requests are made the same way as D1's).

## `gpt-6.2-sol`, prepared and landed on 2026-11-30

**Landed** on `md_dr` by the merge `79085888` of branch `md_dr_gpt62_prep`, in a gap with no batch running. Evidence in `harness/evidence/hosted_gpt62_2026-11-30/`.
- **`config_hash`:** `1d884d75865db5dc0cce3043543d5fcb56ac296d32c06b3307659d001f22dd30` (`harness.pin`; default settings; hook hashes B1 `98e44452…`, B2 and D1 `f510bdc4…`, `src/` at `0d5ff4ec`). Start with `bash env/course/start.sh gpt-6.2-sol`; variables `MDDR_GPT62_SOL_BASE_URL`, `MDDR_GPT62_SOL_TOKEN`; port 30045; reply model exactly `gpt-6.2-sol`.
- **Existing pins, recomputed through each live forwarder after the merge:** `starter` `6f065f2df078`, `standard` `37b38999c1ee`, `claude-haiku-5.5` `0955aad29c20`, `claude-sonnet-5.5` `4a019796fefe`, `claude-opus-5.5` `17611302d5cf`. None moved (`pins_at_landing.txt`).
- **Toy task** (launch line in zsh, kernel sandbox, `toy_runs.txt`): B0 completed, −0.010228 (the base agent's script left the bug in; Haiku's B0 gave the same value once); D1 declared the script broken (`ensemble_thermostat`), applied one revision, −5.1116165 (the reference is −5.1122). The schema-enforced JSON reply went through the harness's own path (`auto:schema`). B0 reported 112 reasoning tokens. Token counts equal the forwarder's (3 requests, all 200; 3985 prompt, 692 completion, 0 cached). `isolation.server_check.matches` true, `model_failure` null. Cost $0.0169. No key or token in any process's command line or environment (114 polls) or in any output file.
- **Self-checks:** see "Self-checks"; the full run at landing is `run_checks_full.txt`.

What follows was written before landing.

Prepared outside the shared checkout while batches were running on `md_dr` (no commit under `harness/` or `env/` there, no LAMMPS on this Mac). It is the same as the Claude 5.5 models: its own `forward_hosted.py` forwarder on port 30045, which refuses `temperature`, `top_p`, `top_k`, `seed` and `reasoning_effort`, with no sampling setting and no reasoning effort sent. Prices are USD 2.50 / 10.00 per million tokens (the user's account page).

**No existing pin moves when it lands.** No harness code changes; `forward.py` and `forward_hosted.py` are unchanged; `ports.sh` only gains a case. Every input to the existing pins was compared between the branch and `md_dr` and is identical: the harness source hash, both forwarders' hashes, the port, cap, script and arguments of each existing model, and each existing configuration file.

What the probes showed (bare API, 2026-11-30, small requests):
- **Reply `model` field:** exactly `gpt-6.2-sol`.
- **Request shape:** `max_tokens` (32768 included) and `max_completion_tokens` are accepted. The harness sends `max_completion_tokens`, and both forwarders accept either. `temperature`, `top_p` and `seed` were accepted and changed nothing visible.
- **Reasoning:** none is sent, so the service default applies, not verified which level. Unlike the Claude models, this one reports reasoning: `reasoning_tokens` at the top of `usage`, included in `completion_tokens`. With no effort sent it reasoned: 5 tokens on a one-line question, 115 to 218 on the base agent's author request. The harness reads reasoning tokens there (as for SGLang) and prices them as output.
- **Structured replies:** the router enforces the schema for this model: plain JSON, no fence. It has not yet been checked through the harness's own path.
- **Cache:** reported (`cache_read_tokens`, `cached_tokens`). A 5518-token prompt sent twice had 5515 cached the second time. No cache price is known, so every prompt token is priced as uncached (an upper bound); `tokens.cache_read_tokens` allows a repricing.
- **Repeats:** identical requests were not answered identically (three free replies and three author replies, all different).
- **Finish reasons:** a cut-off reply arrives as `length`, as for the Claude models.

**Left for landing** (on the planner's word, in a gap between batches):
- **Merge and check:** merge the branch into `md_dr` (`harness/models/gpt-6.2-sol.json`, `env/course/ports.sh`, `harness/testing/run_checks.py`, this README, the evidence).
- **Toy run:** start the forwarder, then run B0 and D1 on the toy task through the launch line, with the key-leak checks.
- **Pin:** `harness.pin --model harness/models/gpt-6.2-sol.json` once the forwarder is up. Its `config_hash` is not known before that, since it includes the forwarder's live description. Recompute the five existing pins as a check.
- **Self-checks:** the full self-checks (113) on `md_dr`. Only `--configs-only` (1 of 1) ran on the branch, because the others run LAMMPS.

## Files

| File | What it does |
|---|---|
| `run_task.py` | the one command: environment and key handling, hash checks, box, agent process, task timeout, leftover sweep, reporting step on a copy, manifest |
| `worker.py` | the agent process for the `LammpsAgent` arms |
| `agent.py` | `HookedLammpsAgent`, the constructor arguments and inputs shared by all arms, `agent_config` |
| `hook.py` | the hook interface, `NoOpHook`, hook loading |
| `report.py` | the reporting step: `analyze.py` → `answer.json` |
| `rerun.py` | rerun a run's submitted files in a clean box |
| `guard.py` | the LAMMPS guard (linked from each run's `bin/`) |
| `sandbox.py` | the box, the sandbox policy and profile, the run's `bin/` and `pylib/`, the agent's environment, the font cache, finding and stopping the run's processes (by sandbox membership, `env/sbcheck/`) |
| `records.py` | pre-run hashes, the append-only event log, reading what a run left without following links |
| `pin.py` | prints the hashes a batch pins (`H_CONFIG`, `H_B1`, `H_B2D1`) |
| `../env/course/` | the course-API forwarders (`forward.py` for `starter` and `standard`, `forward_hosted.py` for the models the public list does not describe) and `start.sh`, `stop.sh`, `env.sh`, `ports.sh` (one forwarder per hosted model) |
| `../env/sbcheck/` | `sbsweep.c` and `build.sh`: the helper that finds and stops every process in a run's sandbox (`list`, `stop`), with its guards (the binary is not committed; its hash is in `config_hash`) |
| `model.py`, `models/` | model configurations, the chat model, cost |
| `replies.py` | the model adapter's reply handling: per-attempt logging, empty-reply retry, JSON requests and repair |
| `measure/` | the Qwen reliability measurement (`qwen_reliability.py`); not part of `config_hash` |
| `settings.py`, `events.py`, `task.py` | shared settings and hashes (with the installed-package fingerprints), the event log and the worker's report socket (`ResultServer`), task loading and task text |
| `cc.py` | arm CC launcher (unverified) |
| `testing/` | scripted test hooks, the fake model server, `run_checks.py` |
| `toy/` | the toy task |
| `evidence/` | summaries of the gate runs |
