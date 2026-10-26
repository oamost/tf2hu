# handoff.md — TEMPORARY, DELETE AFTER THE FIRST POST-REBOOT SESSION READS IT

This file exists only to survive one cold power-off. It is **not** project
knowledge and must be deleted as soon as a post-reboot session has read it, in
the same commit that records whatever it acted on. `AGENTS.md`, `WORK.md` and
`DONE.md` remain the only durable authored Markdown at the root; this is a
one-shot bridge, not a new home for knowledge. Durable facts here have already
been written to Agent Memory.

Read in this order after the reboot: `AGENTS.md` → `WORK.md` → this file.

---

## 1. Where we stopped

Written 2026-10-26 ~01:15 UTC, immediately before the owner powered off.

- **Everything is committed.** The last work commit was `4eeb006`; this file is
  committed on top of it so the tree stays clean across the power-off. Delete
  it and commit the deletion when the post-reboot session has read it.
- **Preflight PASS 32/32**, Agent Memory OK, Serena bound, Superpowers active.
- **No GPU work is running.** The RVC queue was stopped on purpose; the only
  GPU consumers were `kwin_wayland` and an `electron` GPU process.
- **`gpu-unlock` is staged but NOT applied.** Nothing about the host has been
  changed. `/prod/gpu_unlock/gpu_unlock_install.sh` has never run with `--apply`.

## 2. What is proven (commits are the proof)

| Item | Commit | State |
|---|---|---|
| Translation corpus frozen, T6.11 | `b8c4d42` | 18 corpora, **12,006** rows, **0 errors, 14 warnings** (from 56/856 at `b3e8e06`). Corpus digest `e9fd63f6343ea335448facb95aa99d20310c825bb4cc102e90ee139438a1d125`. |
| Accent QA layer, T6.13 | `19b5dd6`, `5b430d1` | `qa/accent_directions.py` + 35 tests. 18 speaker decisions, **4 accented** (medic German, heavy Russian, spy French = high; demoman Scottish = provisional), 14 register-only. Read-only over the corpus. |
| Accent imitation exception | `5b430d1` | `SPY-0180` and `SPY-0448` are the Spy imitating the **Scout** over an earpiece → prefix dropped, not substituted. `singsong`/`singing` taunts deliberately keep the accent. |
| Synthesis request builder, T4.15 | `4eeb006` | `pipeline/synthesis_request.py` (engine-neutral) + `pipeline/drama3_binding.py` (Drama 3 field names). 63 tests. Full suite **178 OK**. |

`WORK.md` T6.14 was added: the accent direction is a **post-first-output
decision** — run the 40-trial blind A/B after RVC, adopt only if audibly
accented, not caricature, and stable take-to-take. It may never be needed.

## 3. RVC state: 11 of 18, and exactly which are missing

Complete under `/prod/audiomodels/tf2hu/` (each has `model.pth` + `provenance.txt`):
`administrator, bot_worker, demoman, engineer, heavy, medic, merasmus, scout,
sniper, soldier, spy`.

**Missing 7:** `pauling, pyro, wheatley, blutarch, redmond, bombinomicon,
mann_brothers`.

`medic` finished at 200/200 (model_hash `4da82a3f…`, peak 18,230 MiB).
`pauling` started preprocessing in the **same second** medic finished and was
killed; `/prod/audiomodels/tf2hu/pauling/` is an **empty directory**. That is
harmless — `completed()` needs both the weight and `provenance.txt`, so it
re-runs from scratch. **All 7 datasets already exist** under
`bin/staging/rvc/dataset/`.

Re-run command — **verified by `--dry-run`**, all 7 report `RUN`:

```bash
cd /private/tf2hu
python3 run/rvc_train.py pauling pyro wheatley blutarch redmond bombinomicon mann_brothers \
  --dataset-root bin/staging/rvc/dataset \
  --command "thirdparty/rvc_env/bin/python run/rvc_step.py --speaker {speaker} --dataset {dataset} --output {output} --rate 48k --epochs 200 --batch 32 --save-every 20 --nproc 8 --fresh" \
  --dry-run     # drop --dry-run to actually train
```

Run it **after** the Argon spike, not before: the spike needs the GPU alone and
takes ~30 min; the remaining training is hours.

## 4. The three T6.2 blockers — owner directive: Gemini 4 Argon high

Model is real and available: **`google/gemini-4-argon#high`** (provider
`google`, variant `high`, status active). The owner's instruction is that these
three must be resolved by that subagent, and chose to dispatch **after the cold
boot**, once, so nothing is lost to the power-off.

### Order of work: Drama 3 first, RVC second — and why that is safe

**Phase A — Drama 3 (Argon, GPU-exclusive).** Build the spike runner, the
adapter and the frozen reference set, then run T3.8/T3.9 and emit the accent
A/B material. Nothing else may touch the GPU during this phase.

**Gate.** The spike report exists *and* has been reproduced by the orchestrator.

**Phase B — RVC (orchestrator, GPU).** Re-run the 7 missing speakers, then
generate the corpus against the measured parameters.

This ordering is not a preference; it is safe because **the spike has no
dependency on the 7 missing RVC models**, verified in both directions:

- T3.9's stimuli are **original clips** from `input/` (`mapping/spike_samples.py`
  is explicitly "metadata-only original-audio references"), so every one of the
  18 speakers can be exercised without a trained model.
- The accent A/B is judged after RVC conversion, and its four speakers —
  **medic, heavy, spy, demoman — are all trained already**. The seven missing
  speakers are none of them.

So Phase A is unblocked today and Phase B changes nothing about it. The reverse
order would waste the spike's exclusivity window on hours of training.

**Hard rule for the dispatch:** Argon may build, test and run the spike; it must
**never start RVC training**. The orchestrator must never start training before
the gate. Both jobs want the whole card, and the spike's output *is* peak VRAM
and RTF (see §4 item 2), so an overlap does not merely risk an OOM — it returns
confident, wrong numbers.

1. **T3.8 / T3.9 never run.** No spike runner exists in `run/`; no spike
   artifact exists anywhere. Must measure: peak memory, RTF, Hungarian
   pronunciation, cross-lingual identity vs the original clips, take-to-take
   variance, build-format and duration behaviour, reference-count sensitivity
   (**1 vs 3 vs 5**), and the accent style prefix as the paired A/B that
   `qa/accent_directions.py --manifest` emits (40 trials, judged **after** RVC).
2. **RVC incomplete** — 7 models, command in §3. **This half is NOT Argon's
   task.** It needs no coding: the command is already verified by `--dry-run`.
   Giving it to a model session means either burning hours waiting for training
   or, worse, starting training alongside the spike. The orchestrator runs it
   after the spike has written its report.

   > **GPU exclusivity is a hard requirement, not a courtesy.** The card has
   > 24,564 MiB total; RVC training peaked at **18,230 MiB** (medic, measured)
   > and the Drama 3 backbone alone is 23.87 GiB of weights — the spec calls the
   > 4-expert-bank configuration the *"24 GB profile"*. Two such jobs cannot
   > share the device. Nothing in the repo enforces this today: `rvc_train.py`
   > only *samples* VRAM to account for its own child's peak, and
   > `--min-vram-mib` is a post-hoc warning, not a gate. There is no lock and no
   > refusal anywhere.
   >
   > The dangerous failure is not the CUDA OOM, which is loud. It is that
   > **T3.8's whole output is peak VRAM and RTF**: with another job resident,
   > peak VRAM reads ~24 GB regardless of the truth and RTF inflates from
   > contention, so the spike returns confident, wrong numbers and T6.2 gets
   > built on them.
   >
   > Therefore the spike runner **must** refuse to start when any other compute
   > process is on the device — naming the PID and its VRAM, exiting non-zero
   > with an honest reason — and must record that the card was clean at start in
   > its report. A test with a fake `nvidia-smi` must prove the refusal.
   > `AGENTS.md` §12 forbids throttling work because something else is running;
   > it does not license sharing a card that cannot be shared, and it says a job
   > that cannot fit is "a job failure to report". Refusing loudly is the
   > compliant behaviour; silently coexisting is not.
3. **No adapter, no frozen production reference set.** `pipeline/` now has the
   *binding* (a pure renderer); nothing spawns the engine, retries, or verifies
   audio. `mapping/spike_samples.py` is the spike selection logic; the
   per-speaker production reference set is still unfrozen.

Suggested exclusive write scope for the Argon subagent (keeps it off this
session's files):

- **may create:** `run/spike_drama3.py`, `pipeline/drama3_adapter.py`,
  `mapping/reference_set.py`, `qa/test_drama3_adapter.py`,
  `qa/test_spike_drama3.py`
- **must not touch:** `translation/`, `input/`, `AGENTS.md`, `WORK.md`,
  `DONE.md`, `/prod/gpu_unlock`, `pipeline/synthesis_request.py`,
  `pipeline/drama3_binding.py`, `qa/test_synthesis_request.py`,
  `qa/test_drama3_binding.py`, `qa/accent_directions.py`,
  `qa/test_accent_directions.py`
- **must not** create new Markdown knowledge files; measurements go to `state/`
  and Agent Memory, and the proven summary goes to `DONE.md` by the orchestrator
- **proof expected:** its tests green plus a measured spike report; the
  orchestrator reproduces it before anything reaches `DONE.md`

It should **reuse** `pipeline/synthesis_request.py` and
`pipeline/drama3_binding.py` rather than reinvent the request contract, and set
`LD_LIBRARY_PATH` through `drama3_binding.env()`.

## 4b. gpu-unlock: the installer's ERROR was a false negative — but there is a second, real bug

Two independent bugs, both verified on the machine.

1. **The installer's verification lies.** Under `set -euo pipefail` it does
   `printf '%s\n' "$initramfs_listing" | grep -q 'gpu_unlock\.ko' || fail ...`.
   `grep -q` exits at the first match (line 409 of 1209), `printf` takes
   SIGPIPE, pipefail propagates **141** — measured, versus `0` for
   `[[ "$l" == *gpu_unlock.ko* ]]`. **All 7 checked artifacts are in the
   image**: the module at `usr/lib/modules/7.2.11-arch1-1/updates/dkms/`, the 5
   blobs under `usr/lib/firmware/gpu-unlock/610.43.03/`, and
   `etc/modprobe.d/gpu-unlock.conf` = `options gpu_unlock targets=0000:05:00.0`.
   The install itself **succeeded**.

2. **The module would never load.** The image's
   `/etc/modules-load.d/MODULES.conf` contains exactly `gpu_unlock?`. mkinitcpio
   copies `MODULES` verbatim; the `?` is only its build-time "optional" marker.
   systemd 262's `modules-load.c` hands each line verbatim to
   `module_load_and_warn()` (`module-util.c`), which calls
   `kmod_module_new_from_lookup()` — **no `?` stripping anywhere**, and
   `do_direct_probe()` swallows the resulting `-ENOENT`. Empirically
   `modprobe -n -v 'gpu_unlock?'` → `Module gpu_unlock? not found`. Since the
   module only helps if it loads *inside the initramfs*, before nvidia binds the
   card, a cold boot with the package as installed **unlocks nothing**.

**Fix (owner-run, ~10 s).** A drop-in that rewrites that one entry to the real
name. It must sort **after** `zz-gpu-unlock.conf`, which filters out any plain
`gpu_unlock` entry before appending `gpu_unlock?` — and mkinitcpio sorts with
`sort -zVu`, which puts `zzz-…`, `zzzz-…`, `zz~…` and `zz0-…` *before* it, so
those names are silently filtered out. Only this name sorts after:

```bash
sudo tee /etc/mkinitcpio.conf.d/zz-gpu-unlock-load.conf >/dev/null <<'EOF'
# mkinitcpio copies MODULES verbatim into /etc/modules-load.d/MODULES.conf and
# systemd does not strip the "?" optional marker, so the package drop-in's
# "gpu_unlock?" never resolves. Rewrite that one entry to the real name.
[[ ${MODULES@a} == *a* ]] || read -ra MODULES <<<"$MODULES"
_gu_modules=()
for _gu_module in "${MODULES[@]}"; do
    [[ ${_gu_module} == 'gpu_unlock?' ]] && _gu_module='gpu_unlock'
    _gu_modules+=("$_gu_module")
done
MODULES=("${_gu_modules[@]}")
unset _gu_modules _gu_module
EOF
sudo mkinitcpio -P
```

Simulated against the real `/etc/mkinitcpio.conf` + package drop-in: `MODULES`
becomes `(gpu_unlock)` and resolves to
`insmod …/updates/dkms/gpu_unlock.ko.zst targets=0000:05:00.0`.

Verify the rebuilt image (no root needed):

```bash
cd /private/tf2hu && mkdir -p bin/staging/ic && cd bin/staging/ic \
  && lsinitcpio -x /boot/initramfs-linux.img >/dev/null \
  && cat etc/modules-load.d/MODULES.conf; cd /private/tf2hu && rm -rf bin/staging/ic
```

Expect exactly `gpu_unlock`, with no `?`. Revert:
`sudo rm /etc/mkinitcpio.conf.d/zz-gpu-unlock-load.conf && sudo mkinitcpio -P`.

## 5. Post-reboot sequence

1. `python3 qa/preflight.py --new-session` → expect `PASS (32 passed, 0 failed, 0 warnings)`.
2. Read `AGENTS.md`, `WORK.md`, this file. Delete this file when done with it.
3. **Verify the gpu-unlock cold boot.** The owner was instructed to run
   `--apply` and the `zz-gpu-unlock-load.conf` fix immediately *before* this
   power-off, so this first boot may already have the unlock active — check
   rather than assume either way:
   ```bash
   journalctl -k -b | grep -E 'SS0=88888888 SS1=00000008|0000:05:00.0: gpu_unlock: unlocked'
   journalctl -k -b | grep -E 'NVRM|Xid'     # expect no Xid, no NVRM init failure
   ```
   If the unlock line is absent, it was either not applied or applied and then
   warm-rebooted (which does **not** clear WPR2 — only a full power-off does).
   Revert if the driver misbehaves: `sudo bash
   /prod/gpu_unlock/gpu_unlock_uninstall.sh --apply` + another full power-off.
4. **Phase A.** Dispatch the Argon subagent (§4) once, background, with the
   scope above and the Drama 3 work first. It may build, test and run the spike;
   it must **not** start RVC training.
5. While it works: nothing else may touch the GPU. `pauling` etc. wait until
   the spike report exists. Do not "make progress" by starting training.
6. **Gate.** Reproduce the spike's proof (its tests green, report present, card
   recorded clean at start). Only then does Phase A count as done.
7. **Phase B.** Start the RVC re-run for the 7 missing speakers (§3).
8. Rebuild T6.2 against measured numbers. Do **not** guess chunk size, reference
   count, precision or offload split — those are T3.8's outputs.

**Before any GPU job, check the card is empty.** The spike and the trainer must
never overlap; `nvidia-smi --query-compute-apps=pid,used_memory,process_name
--format=csv,noheader` must show no project process.

**Reboot order the owner decided:** cold boot with the **current** driver
(615.78.08 / kernel 7.2.11) *first*, and run `pacman -Syu` in a **different**
boot — never in the same boot as first unlock activation.

## 6. Expensive-to-rediscover facts (all verified)

**Drama 3 will not start without the loader path.** Naive invocation dies with
`libcudart.so.12: cannot open shared object file`. The runtime is bundled in the
repo, so this looks like a missing CUDA install and wastes an hour:

```bash
LD_LIBRARY_PATH=$PWD/thirdparty/audio.cpp-bin/runtime ./thirdparty/audio.cpp-drama3/app/audiocpp_cli --list-devices
# CUDA:0 "NVIDIA GeForce RTX 3090 Ti" [GPU], 24161 MiB
```

**The 24 GB profile is documented, not guessed.** `model_specs/fish_drama3.json`
gives `cpu_expert_layers` default **4** and says *"use 4 for a 24 GB profile"*.
The backbone GGUF is 25,634,020,064 B (`thirdparty/drama3-gguf/`), larger than
VRAM by design. So the question is its **cost**, not whether it fits.

**Engine request schema details** (from the spec, not memory):
- `multi_reference_cond` is a **string** containing JSON
  `[{text, audio_path or vq_codes}]` — not a nested array.
- The spec calls the task `clone`; the CLI `--task` enum spells it **`clon`**.
- `output_path` is a real per-request field; the parser rejects unknown fields.
- `--request-sequence` takes a **file path**.
- **Request parsing happens after model load**, so the schema cannot be probed
  with a dummy model. The spike must confirm it.

**Chunking default is off** (`chunk_chars=0` → one request per line, engine's
documented long-form path). Grounded: corpus chars min 2 / p50 21 / p95 68 /
p99 160 / max 581, so only **56 lines** exceed the engine's 200-char default.

**Test commands.** `unittest discover` fails on `qa/` (no `__init__.py`) — list
modules explicitly:

```bash
cd /private/tf2hu
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. thirdparty/venv/bin/python -m unittest \
  qa.test_synthesis_request qa.test_drama3_binding qa.test_accent_directions \
  qa.test_verify_translation qa.test_timing_budget qa.test_verify_packages \
  qa.test_ingest_translation qa.test_context qa.test_carry_audio \
  qa.test_train_manifest qa.test_text_sources
# Ran 178 tests, OK
```

A stray `__pycache__` in `pipeline/`, `qa/`, `mapping/` or `run/` **breaks
preflight**. Bytecode is suppressed with `PYTHONDONTWRITEBYTECODE=1`.

**RVC trainer ordering.** `provenance.txt` is written only **after** the
exported weight is hashed, and the queue advances to the next speaker in the
**same second**. A guard that waits for `provenance.txt` races the spawn.

**Two traps already paid for:**
- `pkill -f 'rvc_step.py --speaker pauling'` inside a `bash -c` guard matches
  the **guard's own command line** and kills the guard. Bracket it:
  `rvc_step[.]py`.
- Freezing the trainer parent with `SIGSTOP` would block the child, because the
  child's stdout is a **pipe**. Kill the parent; never stop it.

**Known fragility, not a blocker.** Every completed model directory contains one
symlink pointing **into the repo**
(`…/thirdparty/rvc/logs/tf2hu_<speaker>/…index`). All resolve today and a real
`index.faiss` sits beside them, but wiping `thirdparty/rvc/logs` would leave one
dangling link per model.

## 7. Owner-only actions

- `sudo bash /prod/gpu_unlock/gpu_unlock_install.sh --apply` — needs the owner's
  password; then **full power-off**, not a warm reboot (the SS0/SS1 selector
  state only clears on power loss). `systemctl poweroff` lands in S5 where the
  PSU still supplies +5VSB, and whether the GPU's standby domain drops there is
  board-specific and unmeasured for this card, so the reliable method is to
  switch the PSU off (or pull the cable) and wait **10–30 s** for the bulk
  capacitors — there is no minimum time beyond that, and no benefit from
  waiting minutes. Revert:
  `sudo bash /prod/gpu_unlock/gpu_unlock_uninstall.sh --apply` + full power-off.
  Verification is empirical, not a function of waiting: `journalctl -k -b`
  either shows the unlock line or it does not.
- The accent A/B listening (T6.14) — the owner's ear decides.
- `pacman -Syu` — separate boot, owner's call.

## 8. Open decisions carried forward

- `syllables()` in `mapping/ingest_translation.py` over-counts (it counts vowels
  inside `<emphasis>` and treats the *au* in "Pauling" as two syllables). Left
  as-is deliberately: it is a conservative gate. `PAULI-0197` is a phantom
  warning from this. Fix only when the synthesis loop needs true durations.
- 14 warnings remain by design (9 heavy screams, `HEAVY-1275`/`MEDIC-0605`
  `Három`, `MEDIC-0146`/`0438` `Csapaaaat`, `PAULI-0197`).
- Accent integration point: when synthesis depends on it, the per-speaker table
  moves `qa/` → `mapping/` and the composer `qa/` → `pipeline/`. Owner
  acknowledged this; it is not done and not needed yet.
