# Hungarian dub quality: research and execution guide

Date: 2026-10-27. Scope: research for **T6.53** in `WORK.md`.
Research baseline: `ee683a71448aa57c44fed108d9b1a4929a6447cc`.

The owner explicitly requested this root-level research document and authorized
GPT-6 Astra for this exceptional session, without delegation. That model exception
does not automatically apply to future sessions. Follow the current `AGENTS.md`.

## 1. Executive conclusion

**Ultimate acceptance target:** full active-corpus Hungarian dubbing, as close as
practicable to the original English recordings in character identity, naturalness,
acting, clarity, comedic timing and usable in-game level. Coverage alone is not
success; neither is a small excellent demo with most lines pending. The owner has
explicitly authorized criticism of frozen translations and implementable revision
tasks where the wording falls below this standard.

**Bulk production should remain blocked pending demonstrated audio improvements.**
The owner's review exposes systemic failures, while several existing checks can
miss the failures or measure the wrong thing. Mechanical model readiness and unit
tests are not evidence of acceptable Hungarian dubbing.

The highest-value next work is to establish stage lineage and correct routing,
then run controlled comparisons. The evidence does not support immediately
retraining every voice or changing every synthesis setting at once.

Priority findings:

1. Filename-based MvM classification reaches **429 active targets outside the
   `mvm/` tree**, excluding Bot Worker. Several reviewed Administrator and human
   mercenary lines consequently enter robot DSP. Source semantics must adjudicate
   the entire set; 429 is a suspicious-routing count, not 429 proven audio errors.
2. Default TTS references overlap **eight reviewed targets**, including
   `SCOUT-1721`, where the owner heard English. Target/reference overlap is proven;
   its causal contribution to English output requires an A/B experiment.
3. The wrapper sends `top_k=30`; bundled runtime documentation recommends 4097
   and reports silence stalls with 30. Installed defaults, bundled documentation,
   and upstream documentation disagree. Test the pinned runtime before changing
   defaults.
4. RVC readiness evaluates `index_rate=0`, but production uses **0.75**. Those
   readiness results do not validate the production retrieval configuration.
5. The composite verifier strips Hungarian diacritics and contains an incorrect
   MvM pitch comparison. These are reproducible code defects, independent of any
   proposed synthesis improvement.
6. Mann Brothers dialogue is treated as one voice identity; all 28 recordings
   need verified turn ownership and appropriate multi-speaker routing.
7. Duration fitting exists but is not wired into the final encoder's mastering
   call. QA must inspect the final decoded output, not only intermediate WAVs.

**Research limits:** this session inspected code, source metadata, all owner
feedback, non-generating checks, and public references. It did not independently
listen to the audio, generate new takes, retrain models, or prove an audible fix.
No old `bin/` staging artifacts were inspected.

## 2. How a future session should use this document

1. Run the mandatory preflight and read `AGENTS.md`, `WORK.md`, `handoff.md`, this
   document, and relevant Agent Memory notes. Respect current model permissions.
2. Ask the owner which bounded T6.53 phase to execute if no phase was specified.
   This document proposes an execution sequence; it does not replace priorities
   or constitute completed work.
3. Recheck the baseline facts against current code. Locate symbols by name rather
   than relying on historical line numbers.
4. Preserve the 2026-10-27 feedback and its audio hashes. Never overwrite a bad
   take and then claim its old judgment applies to a replacement.
5. Execute one bounded change or experiment, reproduce its proof, record the
   outcome in Agent Memory, and commit a coherent unit. Keep T6.53 outstanding
   until its actual acceptance conditions are proven.

Repository constraints still apply: Python-authored tooling; game-specific policy
in `mapping/`; reusable audio components in `pipeline/`; dependencies and caches
in `thirdparty/`; final audio only in `output/`; pristine originals in `input/`;
trained models in `/prod/audiomodels/tf2hu`; one `log.txt`; durable machine records
in `state/tf2hu.db`. Do not introduce extra report/log files or Markdown trees.
Temporary generated audio is runner-owned staging, not durable evidence. Have the
runner expose hashes and stage comparisons through supported QA/viewer paths;
agents must not rummage through `bin/`. Preserve reproducible recipes and durable
judgments even when generated intermediates are disposable.

### Evidence vocabulary

| Label | Meaning |
|---|---|
| Verified code/metadata | Reproduced from the baseline checkout or declared artifacts |
| Owner observation | Perceptual judgment in the immutable feedback, not independent listening by this researcher |
| Published evidence | Documentation or a paper; applicability to this runtime and corpus remains to be tested |
| Hypothesis | Plausible causal explanation requiring a controlled experiment |
| Proposed | Future implementation, test, or acceptance procedure; not already delivered |

## 3. Frozen review and current baseline

`qa/owner_feedback_2026-10-27.tsv` contains **176 judgments: 34 ok, 142 bad**.
SHA256:

```text
ddd62d3c24b9a02b220abbd0420793f7b1861df01f912ac3ce88bc3afe726fbb
```

The source audition page hash recorded by the feedback is:

```text
330f1e5fec1fe13c08e58c6c5517740d5669dabec45883b7a86af3222a9a19e5
```

All 18 speaker auditions have at least one bad judgment. All 48 reviewed MvM
cards are bad (37 normal, 11 giant); Bot Worker is 8/8 bad and Mann Brothers is
10/10 bad. Two selected cards have no supplied judgment: `MEDIC-0110` and
`PYRO-0251`. `SPY-0571` has verdict `bad` despite note “perfect”; retain both
fields unchanged and ask the owner when that discrepancy matters.

The 34 positives are regression controls, not necessarily flawless recordings:
some notes include pronunciation or text concerns. Preserve the actual verdict
and detailed note rather than reducing all evidence to a single score.

Reproduced baseline commands, from the repository root:

```bash
python3 qa/preflight.py --new-session
```

Result at research start: 32 PASS, zero failures or warnings. Use `--new-session`
only at the start of a genuinely new session; otherwise omit it.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python -m run.rvc_readiness --json
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python -m qa.dub_qa_loop --coverage
```

Readiness exited 0 and reported **16/18 mechanically ready**; Administrator and
Pyro remain blocked. Coverage exited **1**, reporting 795 dropped, zero carried,
zero synthesized and **11,933 pending**. An expected nonzero coverage result is
not a successful dub and should not be hidden.

The intended production chain remains:

```text
HU text + direction + EN references
    -> Drama 3 raw Hungarian
    -> RVC identity conversion
    -> mapped variant DSP
    -> mastering / encoding
    -> final decoded QA + owner review
```

Pure Drama output is an essential diagnostic control. This research does not
make a product decision to replace the intended Drama 3 → RVC chain.

### Existing decisions and experiments to preserve

- **Pyro acceptance is by owner ear only** (T6.41/T6.49). Textless mumbling must
  not be forced through lexical ASR acceptance or described as a measured PASS.
  Keep the two positively reviewed mask takes as controls against the seven bad
  robot takes; neither subgroup establishes blanket speaker acceptance.
- **Bot Worker currently borrows Scout**. Its own rejected model and the eight
  rejected donor audition takes are distinct evidence. Compare donor suitability
  and DSP separately; do not equate a ready Scout model with accepted Bot Worker.
- T6.39 already excluded `mvm/` robot recordings and foreign-owned material from
  identity training. `DONE.md` records zero such selected rows after correction.
  Do not repeat the obsolete diagnosis that the current manifest still includes
  all 3,740 previously selected robot clips. The present routing issue and the
  remaining mixed-dialogue/contaminated-source issues are separate findings.
- T6.40 already wires deterministic per-line RVC seeds. Extend actual-attempt
  lineage without replacing that seed contract or claiming it is absent.
- T6.14/T6.34 already define 40 subtle-versus-strong accent pairs. T6.22 has a
  frozen reference-count replication design; T6.27 has a measured-null 36-line
  delivery-reference experiment awaiting the owner's ear. Reuse these designs for
  their original questions. A new failure-isolation test must be labeled as such,
  not silently substituted for a frozen benchmark. Existing staging recovery
  requires the owner's explicit authorization under the repository contract.
- T6.50 records the RVC sampler's silent short-clip exclusion and asks for honest
  effective training counts. Before any retraining, account for that exclusion,
  especially sparse Bot Worker data; do not infer usable training volume from
  manifest rows alone or change sampler boundaries without measured justification.
- T6.46 already identifies per-line RVC startup overhead. The graph declarations
  and retraining/audition dispatch bindings for T6.47 **already exist** in
  `run/catalog_db.py` and `run/step_dispatch.py`; the remaining obligation is
  complete one-entrypoint execution/proof. Its older tracker wording described
  an obsolete pre-implementation state. Consume the existing components rather
  than designing a parallel runner or declaring the entrypoint complete.

## 4. Verified findings and their implications

### 4.1 MvM context is conflated with robot voice identity

Inspect `mapping/variant_profiles.py`:
`classify_line_variant`, `resolve_line_dsp_variant`, `_pitch_ratio`,
`compute_mvm_pitch_ratio`, `build_mvm_ffmpeg_filter`, `apply_variant_dsp`.

`classify_line_variant()` classifies `_mvm_` anywhere in a filename as
`mvm_normal`, alongside the actual `mvm` directory and Bot Worker special case.
Current active classification totals are:

| Variant | Active targets |
|---|---:|
| base | 6,745 |
| mvm_normal | 2,845 |
| compmode | 922 |
| mvm_giant | 1,294 |
| pyro_mask | 127 |

The 429 MvM-classified targets outside `mvm/`, excluding Bot Worker, break down
as Administrator 21, Demoman 23, Engineer 66, Heavy 89, Medic 75, Scout 29,
Sniper 23, Soldier 82, Spy 21. Reviewed examples:

| ID | Source path relative to `input/sound/vo/` |
|---|---|
| ADMIN-0201 | `announcer_mvm_eng_tele_activated05.mp3` |
| ADMIN-0206 | `announcer_mvm_engbot_arrive03.mp3` |
| ADMIN-0207 | `announcer_mvm_engbot_dead_notele01.mp3` |
| MEDIC-0129 | `medic_item_zombiebird_mvm_win01.mp3` |
| MEDIC-0196 | `medic_mvm_heal_shield05.mp3` |
| SNIPE-0920 | `sniper_mvm_loot_rare02.mp3` |

**Implication:** a game mode or subject mentioned in a filename cannot establish
the acoustic identity of its speaker. Validate game sources and listening before
authoring explicit routing policy. Do not replace this heuristic with another
unverified universal path rule.

Pitch processing compounds the routing risk. `_pitch_ratio()` compares source
F0 with fixed per-speaker baselines, clamps normal robots to 0.45–0.90 and giants
to 0.38–0.65, and falls back to 0.64/0.44 when a baseline is absent.
Administrator has no baseline, so a misrouted Administrator receives 0.64.
These intervals never allow unity or upward correction. They do not measure the
actual post-RVC take against the desired original robot voice.

The robot filter explicitly includes:

```text
aecho=0.8:0.78:3|7:0.19|0.12,tremolo=f=31:d=0.13
```

That is intentional added echo/modulation on robot paths. It cannot explain echo
on every base voice. Compare post-RVC, pitch-only, filter-only and combined audio
before selecting a replacement robot recipe. Evaluate identity and intelligibility
against original robot recordings, not just a lower F0. Pyro mask and Bot Worker
donor handling require their own controls; neither is validated by mercenary
robot success.

### 4.2 Default references can contain the exact target

Inspect `mapping/reference_set.py`: `_evaluation_ids`, `select_reference_clips`,
`select_register_reference_clips`, `references_for_line`, `voice_owner_for_path`;
and `run/generate_dub.py:plan_speaker`.

Default reference selection excludes the legacy `mapping/listening_samples.tsv`
evaluation set, not every current synthesis target. Eight reviewed targets occur
in their speaker's default three-reference pack:

```text
BOMBI-0003
BW-0004, BW-0003, BW-0002
MB-0007, MB-0016, MB-0002
SCOUT-1721
```

Scout's third reference is exactly
`toughbreak/scout_quest_complete_hard_06.mp3`, with English transcript
“Ho, ho, ho, nice! We finally get dat done?” and target Hungarian
“Hóhó, szép! Végre megvan?”. The owner heard English on that target.

**Proven:** current default selector overlap. **Not proven:** that this overlap
caused the historical take to be English. Confirm the old take's actual reference
hashes if available; otherwise mark its historical configuration unknown.

The delivery-matched selector excludes the exact target path, but production
defaults `delivery_match_refs=False`. Enforce target exclusion independently of
adopting delivery matching. Prior null delivery-matching experiments do not answer
the target-exclusion question. Include aliases/content groups when defining
exclusions; a renamed duplicate is still leakage. Define honest behavior when a
sparse speaker has too few independent references rather than silently reusing
the target.

### 4.3 Drama runtime settings require a version-specific experiment

Inspect `pipeline/synthesis_request.py:Sampling` and `Request.prompt`,
`pipeline/drama3_binding.py:request_options` and `to_sequence`, and
`pipeline/drama3_adapter.py:build_cli_sequence`, `parse_cli_output`, `run_sequence`.

Verified effective defaults:

| Parameter | Baseline |
|---|---|
| temperature | 1.0 |
| top_p | 0.9 |
| top_k | 30, explicitly serialized by our wrapper |
| engine text_chunk_size | 200 in pinned model spec |
| engine default frame cap | 1,024 |
| production override | 512 frames per chunk, approximately 23.8 seconds |

Do not confuse request-level `chunk_chars` with the engine's text chunk size.
Log the actual serialized request, not only dataclass defaults.

Bundled `thirdparty/audio.cpp-docs/fish_drama3.md` says `top_k=4097` avoids
reported 9–21-second silence stalls seen with 30 and describes a 128-character
chunk default. Its SHA256 is:

```text
80fa84f82a7be6a3dcd5745a1f076047c0ed5c8b515b96f7cd665148238393c6
```

The pinned spec at
`thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json` agrees with 30/200;
SHA256:

```text
3f902b50fb5a84fa8bb58522d510ad7de3a4030d4f92cfd7dd516a0663b1132f
```

The fetched `drama-3-native` branch documentation also describes 200; official
Fish inference documentation still describes 0.7/0.7/30. These are versioned,
conflicting sources, not a reason to silently update production. First vary
top-k alone, then chunk size alone, holding reference pack, prompt and seeds fixed.
Track stalls, truncation, repeated words, language, pronunciation and identity.

`Request.prompt` already appends **`[language: hu]`**. The Drama 3 technical report
documents that syntax in Appendix C. Do not diagnose this as missing language
conditioning. Free-form directions are supported, but guaranteed Hungarian accent
control, arbitrary SSML, and IPA input are not established by that fact.

`run_sequence()` returns parsed `reached_limit` metadata but accepts a valid WAV
without rejecting that flag. A syntactically valid waveform can therefore be an
unfinished sentence. Propagate limit status into QA and resume evidence; design a
test where a valid WAV plus limit flag cannot become an accepted completed line.
The adapter increments retry seeds by 1,000, while higher layers also manage
attempt seeds. Provenance must record the effective seed for each actual attempt.

Installed model identity:

```text
drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf
25,634,020,064 bytes
ea8b2e595026e6ec8570606d8633415ed3b016659f8415ba24de315e8ce60aeb
```

The adapter pins CLI SHA256
`45e0887278e086948781739ae233730bdec803962158d0fddda3f93e023ade1b`.
Do not describe this specialized model as an interchangeable plain Q4 artifact.
Precision labels alone prove neither better nor worse Hungarian.

The runtime documentation calls the port experimental, notes incomplete
emotion/nonverbal behavior, and does not establish broad multilingual perceptual
parity. Backend/offload changes can change seeded audio. Official Drama 3 claims
must be distinguished from capabilities proven through this adapter.

### 4.4 Production RVC is not the configuration validated by readiness

Inspect `pipeline/voice_synth.py:SpeakerVoiceProfile` and `_convert_rvc`,
`pipeline/rvc_convert.py:RvcParams`, `verify_rvc_model`, `build_rvc_command`,
`convert_batch`, and `thirdparty/rvc/infer/vc/pipeline.py`.

Production uses `index_rate=0.75`, `protect=0.33`, pitch shift 0, RMVPE, and
`rms_mix_rate=1.0`. Readiness gate evidence uses index rate 0. All 18 canonical
model bundles have **`index.faiss`**. This is a configuration-validation gap,
not evidence that retrieval indexes are missing.

The vendored implementation is authoritative for parameter semantics:

- Retrieval blends nearest-neighbor features with the original HuBERT features.
- For unvoiced frames, protection mixes the original features back in.
- `protect=0.5` disables that protection; smaller values strengthen it.
- With index rate 0, retrieved and original streams coincide, so this protection
  comparison is effectively redundant.

Experiment on **identical raw Drama audio**: RVC off as diagnostic control,
index 0, then index 0.75 at otherwise identical settings. If retrieval matters,
test protection 0.33 versus lower values, e.g. 0.1 and 0.0, on the same inputs.
Evaluate final consonants, fricatives, breaths, vowel length, identity and noise
separately. A better recognizer score at the cost of identity is not an automatic
winner. Do not claim protection repairs errors already present in raw TTS.

Retrain only when the failure is localized to model/data quality after inference
settings are controlled. Keep candidate models separate in the external trained
store, with dataset/index hashes, pretrained identities, parameters and source
exclusions recorded. Preserve the canonical model until candidate adoption is
proven through the real production configuration and held-out audio.

### 4.5 Existing QA can miss precisely the reported pronunciation defects

Inspect `qa/verifier.py:_normalize`, `verify_take`, `compute_composite_badness`,
`_whisper_model`; `qa/audio_qa.py:normalize_hu_for_asr`, `token_similarity`; and
`qa/audio_intel.py:gate_batch`.

Two reproduced counterexamples:

```text
verifier._normalize('kész') == verifier._normalize('kesz')
verifier._normalize('Amerika adta a majmot')
    == verifier._normalize('Ámeriká ádtá á májmot')
```

Both are true because the composite verifier removes diacritics. The shared
`qa.audio_qa.normalize_hu_for_asr` preserves them; do not describe all ASR paths
as having this defect. Also:

```text
token_similarity('futárt', 'futár') == 0.9090909090909091
```

A high character score does not establish that a word ending was spoken.

`verify_take` defines `f0_ratio = HU_final / EN_original`. Yet
`compute_composite_badness` flags “MvM robot pitch shift missing” when that ratio
is greater than 0.85. Matching robot pitch at ratio 1 therefore receives an
incorrect flag. The reproduced dictionary returned score approximately -0.4025
with this flag: **the erroneous flag is proven, not an unconditional final
rejection of every such take**. Keep this distinction when repairing the metric.

The current verifier uses offline Whisper small, CPU int8, forced Hungarian.
Forced `hu` decoding is not proof that the input audio is Hungarian. Short lines
bypass the main similarity rejection and need specialized or human evaluation.

Proposed QA hierarchy:

1. Routing, lineage, finite metrics, missing audio and generation-limit checks.
2. Unprompted transcription with accent-preserving normalization; separate
   insertions, omissions, repetitions, foreign-language spans and word endings.
3. A second independent acoustic/CTC view where useful; disagreement means review.
4. Forced alignment of known text for timing only, not proof the text was spoken.
5. Native Hungarian listening for segmental accuracy, identity and performance.

Compare current Whisper small with multilingual `openai/whisper-large-v3`,
Hungarian-tuned `Trendency/whisper-large-v3-hu`, and an independent Hungarian CTC
model. Published model-card accuracy is not TF2 accuracy. Calibrate on these
owner-labeled failures and reserve unseen lines for validation. Never provide the
expected sentence as a transcription hint and then treat the match as proof.

WhisperX v3.8.6 explicitly supports `hu` alignment through
`jonatasgrosman/wav2vec2-large-xlsr-53-hungarian`. Its card requires 16 kHz and
reports 31.4% WER/6.2% CER on old Common Voice. This supports a timing experiment,
not treating the aligner as a Hungarian pronunciation oracle.

### 4.6 Hungarian articulation and acting need independent evaluation

Owner reports include s/sz confusion, vowel-quality/length errors, missing
consonants and endings, wrong-language output, flat questions/exclamations,
missing singing/breathing, and wrong pauses or intensity. Important anchors include
`ENGIN-0217`, `SCOUT-1721`, `PAULI-0335`, `HEAVY-0495`, `SCOUT-1539`, and the
detailed notes in the feedback TSV.

Hungarian `s` is /ʃ/, `sz` is /s/, and `cs` is /tʃ/. The a/á and e/é pairs differ
in vowel quality as well as duration. Phonological vowel/consonant length interacts
with prosodic timing; an indiscriminate speed-up may erase important distinctions.
Do not impose a generic English rising-question contour on Hungarian dialogue.

Keep the reviewed orthographic Hungarian translation as source truth. Use
separate, explicit pronunciation/performance mapping when required, rather than
mutating spelling to coax one engine. Translation revisions require owner
approval and should be distinguished from synthesis defects.

There are 9,495 active lines with empty tag fields and 2,438 with nonempty tags.
`HEAVY-0495` (singing) and `SCOUT-1539` (breathing) have empty tags. Empty tags do
not prove absent acting: text, references and other directions also condition it.
They do justify checking that important events are explicitly represented.

Inspect `qa/accent_directions.py:prefix_for`, `pipeline/drama3_tags.py`,
`pipeline/synthesis_request.py`, and their integration in `run/generate_dub.py`.
Compare baseline direction with one targeted direction at a time. Keep accent,
emotion, loudness and speaking rate separate. Native Hungarian clarity must survive
the character's accent; an accent instruction must not substitute English phonemes.
Drama 3 documents point/scoped tags, duration hints, multiple references, revision
and infill, but each needed feature must be smoke-tested through the pinned runtime
before building workflow dependencies on it.

### 4.7 Mann Brothers needs verified multi-speaker ownership

Inspect `translation/mann_brothers.tsv`, `mapping/train_manifest.py:generate`,
`mapping/train_manifest.tsv`, and reference ownership in `mapping/reference_set.py`.

All 28 dialogue recordings use the single `mann_brothers` identity. The training
manifest assigns 21 train and seven holdout despite identifying these as a shared
recording rather than a solo owner. Default references also contain multi-speaker
dialogues. Owner review rejects all ten reviewed examples.

Proposed route:

1. Listen to each original and author verified turns: source interval, audible
   performer/voice owner, corresponding HU span, intended pause/overlap, confidence.
2. Resolve Blutarch/Redmond independently. Do not infer speaker from alternating
   dashes alone. Inspect impersonation and overlap, including the father dialogue
   in `MB-0027`/`MB-0028`.
3. Generate turns with correct, clean references, convert each through its own
   voice model, then compose the timed dialogue in a game-agnostic component.
4. Validate the complete scene's interaction, timing and identity after encoding.

Compare native multi-speaker Drama generation only if its speaker/reference
binding is proven. It does not remove the need for per-speaker RVC handling.
Mixed dialogue must not silently train a purported single-speaker identity.
Any dataset revision must preserve group-level holdouts and provenance.

### 4.8 Source contamination is real evidence, but its propagation is unproven

`WHEAT-0127` and `WHEAT-0128` are owner-reported contaminated source examples.
The training manifest includes them as train clips, durations 32.5304 and
19.0774 seconds, both group `2b5614a4587c8918`. Their paths are:

```text
items/wheatley_sapper/wheatley_sapper_idle04.mp3
items/wheatley_sapper/wheatley_sapper_idle05.mp3
```

Neither is in the default three TTS references. Direct reference contamination
from those two clips is therefore not established. Training/retrieval contamination
and misleading source-based duration/loudness measurements are separate hypotheses.

For echo/noise in Blutarch, Bombinomicon, Merasmus, Redmond and Mann Brothers,
locate the first stage where the defect appears. Use clean source selection first.
If cleanup is required, compare a dry control against a method matched to the
contamination:

| Candidate | Appropriate experiment | Main limitation |
|---|---|---|
| NARA-WPE | Late reverberation reduction | Does not generally remove music or stylized delay effects; evaluate mono suitability |
| DeepFilterNet | Stationary/background noise reduction at 48 kHz | Can damage breath/fricative detail; not a universal dereverberator |
| Demucs | Music-versus-vocal separation | Musical separation assumptions; original repository unmaintained; possible speech artifacts |
| Source exclusion / clean crop | Clearly contaminated training/reference material | May leave too little representative material for rare voices |

All are candidates, not selected dependencies. Pin and bootstrap only the chosen
experiment's tools. Never alter pristine `input/`; identify derived preparation
through source hashes, intervals and parameters. Compare intelligibility and
identity as well as apparent cleanliness. Do not remove intentional character
effects merely because they resemble noise.

### 4.9 Timing and mastering do not yet prove final installable quality

Inspect `run/generate_dub.py:encode_to_output` and `generate_speaker`,
`pipeline/audio_mastering.py:master_audio`, `trim_silence_pcm16`,
`normalize_pcm16`, `TimingPolicy`, `compute_tempo_adjustment`.

`encode_to_output()` passes `reference_audio` to `master_audio()` but not
`target_seconds`. Its available tempo-fit logic is therefore not used by that
call. Main duration gates reject ratios at least 2.5 or below 0.35 and flag at
least 1.6 for review. These broad bounds are not game-slot timing acceptance.

Current trimming uses individual sample amplitudes at -45 dBFS with 30 ms pad.
Whole-clip RMS normalization uses reference clamps -32..-8 dBFS and peaks
-6..-0.2 dBFS. Pauses, source noise and intentional effects can bias those
measurements. A non-PCM16 fallback encoding path can bypass reference mastering.

Required experiments:

- Compare start/end consonants and intentional breaths before/after trimming.
- Distinguish total file duration, active speech, pauses and effects tails.
- Prefer performance/duration conditioning before strong time stretching.
- Test bounded pitch-preserving stretch (`rubberband` or `atempo`) only after
  measuring its effect on Hungarian length contrasts and character delivery.
- Compare short-form/active-speech loudness with whole-clip RMS; calibrate against
  appropriate originals and owner controls, not blanket broadcast -23 LUFS.
- Check decoded encoded audio for clipping/true peak, duration, padding and content.
  Momentary 400 ms and short-term 3 s loudness need special handling for tiny barks.
- Ensure every encoding path receives equivalent required QA and mastering policy.

Some current gates run before final mastering/encoding. Final QA must run on the
decoded installable output, and final owner judgments must bind to that hash.

### 4.10 Production acceptance differs across entrypoints

Follow-up non-generating probes reproduced the following facts:

| Check | Result |
|---|---|
| `plan_speaker('administrator', require_rvc=True)` | `rvc_ready=True`, no blocked reason |
| `readiness(speakers=['administrator'])` | `ready=False`: gate criteria missing, not current `textless-v2` |
| Bot Worker planner and readiness | Both ready through Scout donor |
| Formal `qa/audition_signoff.tsv` | Header only, zero sign-off rows |
| Generation CLI with no flags | RVC on, `verifier_mode='off'`, identity gate false |
| `run.dub_supervisor.resume_command()` | Launches generator without a verifier-mode flag |

`plan_speaker.validated_digest()` checks model hashes and `validation.passed`,
but not current gate criteria. `run.rvc_readiness._evidence()` additionally
checks gate status and criteria version. `run_dub()` consumes the planner's
result. Thus the stronger readiness inventory is **not** universally enforced
by direct production invocation. Fix this with one shared evidence evaluator,
not another divergent copy; retain the distinct owner-ear basis for Pyro.

The graph's `_audition_evidence()` does require current page/model-bound owner
acceptance, and `SignoffStore.donor_veto_for()` exists. However, the durable 176-row
feedback is not automatically that formal sign-off record. Do not conclude from
its existence that every launch path already blocks the rejected configuration.
Reconcile rejection at its actual scope: a rejected take/path is not necessarily
a rejected model. Do not auto-import every bad card as a model-wide veto, or
turn a contradictory note into approval.

The composite verifier is optional on the direct CLI and absent from the
supervisor's generated command. The simpler intelligibility gate still runs;
this is **not** a claim of zero QA. After correcting/calibrating the verifier,
enforce the production acceptance contract through every production launch path,
including resume. Diagnostic previews must retain their distinct non-production
status and final encoding must still be checked.

`run/run.sh` exposes graph step planning/dispatch, but `_commands()` currently
binds only `rvc_identity_retrain` and `owner_identity_audition`; other steps return
`None`. The viewer and graph are not proof that the no-argument path executes a
complete accepted dub. T6.47 should finish existing bindings and end-to-end proof,
not recreate already-present graph declarations.

### 4.11 Resume does not consume the stored production profile identity

`run/generate_dub.py:plan_speaker` reuses an output when line hash, reference hash,
RVC model hash and output bytes agree and rejection/preview conditions permit it.
The accepted ledger record stores `profile_hash`, but the reuse predicate does
**not compare it**. A mocked, non-generating probe with a deliberately obsolete
profile hash returned `completed_lines=1` when its existing compared fields matched.

Also, `_refs_hash()` hashes reference path strings and transcripts, not reference
audio bytes. `pipeline.voice_synth.profile_fingerprint()` includes sampling and
some RVC settings/provenance, but does not itself fingerprint reference bytes,
retrieval index bytes, mastering/encoding recipes or all relevant code.

This is a concrete risk to quality iteration: improved parameters can leave old
bad output appearing complete. Define a versioned effective recipe fingerprint,
include source/reference content and all downstream quality-relevant parameters,
and consume it on resume. Preserve the ledger and model history; invalidate only
affected stages. Treat this as a reproducibility repair, not a reason to force a
full reset on each experiment.

### 4.12 Delivery metadata can be present but never reach the prompt

`load_speaker_lines()` retains source `delivery`, but its `style` is the accent
prefix only. `run_dub.process.spec()` constructs `SynthLineSpec` from Hungarian,
tags and that style; it does not serialize delivery. With default delivery-matched
references disabled, source delivery does not become a performance instruction.

For example, the source metadata for `HEAVY-0495` explicitly says **“singsong,
mocking”**, while the Hungarian tag field is empty. `SCOUT-1539` retains
“taunt: perform it, do not just say it” as metadata but its requested Hungarian
contains no mapped breath/pause events. This is more specific than the earlier
observation that tag fields are often empty: useful metadata exists upstream but
is not automatically applied. Metadata may itself contain quoted secondary speech
or broad categories; do not blindly prepend it all as a direction.

There is also a representation gap. `Request.prompt` puts every `tags` item before
the text, and `Request.problems()` rejects square-bracket events inside the text.
The official model supports point events, but the project's current request
contract cannot place them between Hungarian words. `qa/verify_translation.py`
rejects ellipses; `SNIPE-0988` uses one `<slow>...</slow>` span instead of the
original's separate beats. A whole-line slowdown is not equivalent to timed pauses.

Implement position-aware performance cues separately from lexical translation,
validate their anchors against the unchanged text, and render only syntax proven
through the pinned backend. Existing runaway-silence concerns justify controlled
pause experiments, not deleting a performance requirement. Review the unsupported
strength of the comment in `pipeline/drama3_tags.py` that punctuation is the
“only reliable intonation cue”: the owner's counterexamples already show that
punctuation alone does not guarantee the required delivery.

### 4.13 Concrete translation defects and revision candidates

These comparisons use current tracked Hungarian and catalogue English, read by
stable ID; lexical critique is distinct from an audio finding. The owner explicitly
requested the first six changes in `handoff.md`. Suggested alternatives below
are proposals until their context, timing and owner decision are recorded.

| ID / source slot | Current wording and issue | Bounded revision work |
|---|---|---|
| ADMIN-0554 / 1.0268 s | “Good game!” → “Jó játék!” is a literal rendering less natural as post-match praise | Apply/review owner's “Szép játék!” in the competitive context; verify spoken fit |
| ENGIN-0049 / 3.6833 s | “Nem tudom, ti, de én versenyképes vagyok!” has an incomplete first clause; “versenyképes” means capable of competing, not necessarily feeling competitive | Review owner's fuller opening and an idiomatic competitive-mood ending, preserving Engineer's confidence and slot |
| HEAVY-0084 / 0.8177 s | “Charge me!” → “Tölts be!” is the wrong verb construction for requesting the Medic's charge | Owner requests “Tölts fel!”; verify game terminology and very short spoken slot |
| PAULI-0325 / 13.2782 s | “Hey, it's Pauling.” → “Szia, Pauling.” addresses Pauling instead of identifying the speaker | Owner requests “Szia, Pauling beszél”; review the full scene's timing, place name and interruption/joke structure |
| SCOUT-1644 / 0.8177 s | “Who wants to flip?” → “Ki fordul?” loses the partner-taunt/backflip meaning | Owner requests “Ki akar egy hátast?”; resolve its substantial short-slot pressure through source/action context and performed timing, not forced syllable compression |
| SCOUT-0060 / 0.9143 s | “Am I flankin'?” → “Oldalra megyek?” loses tactical flanking meaning | Owner's fragment “kerülök” needs a complete contextual question and timing check |
| BLUTA-0045 / 18.9468 s | “vastag koponyájú nyálkák” is an awkward literal insult; “egy dolgot adtam ... lőjék” renders giving a task as giving a thing | Review idiomatic Hungarian insult/task phrasing while preserving Blutarch's contempt, joke and duration; this additional critique is researcher judgment, not a new owner verdict |
| SCOUT-1539 / 4.9190 s | “Feljegyzés: te vagy a legjobb edzésben!” weakens “Note to self” self-address and sounds literal in its exercise boast | Review an idiomatic self-directed boast together with the breath/beat mapping; separate wording approval from performance tests |

The `source='repo'` catalogue label in these probes is a current provenance label,
not proof that content was copied from the legacy repository. No legacy content
was accessed for this review. Verify ambiguous English using game-derived sources
and allowed public corroboration rather than assuming a label proves origin.

`qa/verify_translation.py` checks IDs/order/paths, nonempty fields, tag syntax,
ellipses and syllable warnings. It does **not** establish semantic fidelity,
natural Hungarian, correct addressee, humour or in-character register. A zero-error
translation check therefore cannot freeze bad prose as accepted quality.

For T6.1, review the corpus in bounded, resumable batches per speaker and scene.
Record source/translation hashes, context, exact proposed change and rationale;
separate owner-requested edits from new proposals. Prioritize wrong meaning,
speaker/addressee errors, literal idioms, lost jokes and impossible short slots.
Retain IDs and prior revisions in git, and re-render only lines whose accepted
text/direction changes. Do not regenerate whole completed translation files.

### 4.14 RVC training audit: what was learned, and what the gate actually proves

Follow-up audit read the 18 canonical `provenance.txt` records in the external
model store, recomputed all 18 `model.pth` hashes, opened all 18 FAISS indexes,
and read the current manifest and training/validation code. **All 18 model hashes
match provenance; all 18 indexes are nonempty, 768-dimensional indexes.** Only
Administrator's canonical provenance contains a top-level `index_hash`; that hash
also matches. The other 17 indexes are present but lack that top-level binding.
No model, index, provenance or training artifact was modified.

**Historical errors already addressed:** Agent Memory records that the original
18-model run trained from random initialization without the official pretrained
pair. A recovered Administrator comparison showed much better round-trip speech
after pretrained fine-tuning. The current `training_command()` refuses missing
pretrained weights unless explicitly overridden by `--allow-scratch`. Likewise,
T6.39 removed actual `mvm/` robot clips and foreign-owned Bombinomicon clips from
the identity dataset, and the ghost-boo exclusions are present. Do not spend
another session rediscovering those fixes as if the current models were all still
scratch-trained or all current training data still contained robots.

**Current canonical provenance:** 16 speakers have recorded pretrained fine-tune
evidence, all recording 40 epochs. Administrator and Bombinomicon include recovered
settings; the other 14 include explicit pretrained metadata. Bot Worker and Pyro
canonical records retain old 200-epoch commands without this fine-tune evidence;
the rejected Bot Worker candidate and reviewed Pyro candidate are separate
artifacts. Bot Worker production resolves to Scout, not its old canonical weight.
Administrator's reviewed current-data candidate is also distinct from its stale
canonical proof model. Never conflate installed, candidate and audition identities.

Pinned pretrained identities in the fine-tune evidence:

```text
f0G48k.pth  b5d51f589cc3632d4eae36a315b4179397695042edc01d15312e1bddc2b764a4
f0D48k.pth  2269b73c7a4cf34da09aea99274dabf99b2ddb8a42cbfb065fb3c0aa9a2fc748
```

The **current manifest**, not an assertion about every historical training run:

| Speaker | Train / holdout sources | Train minutes | Train source clips under 0.75 s |
|---|---:|---:|---:|
| Administrator | 717 / 85 | 43.46 | 1 |
| Blutarch | 119 / 13 | 9.32 | 0 |
| Bombinomicon | 60 / 2 | 5.90 | 0 |
| Bot Worker | 6 / 2 | 0.07 | 4 |
| Demoman | 458 / 64 | 20.27 | 18 |
| Engineer | 571 / 56 | 18.73 | 42 |
| Heavy | 656 / 75 | 27.91 | 27 |
| Mann Brothers | 21 / 7 | 4.08 | 0 |
| Medic | 444 / 51 | 16.20 | 21 |
| Merasmus | 677 / 96 | 59.22 | 7 |
| Pauling | 280 / 63 | 15.99 | 13 |
| Pyro | 113 / 17 | 2.39 | 16 |
| Redmond | 91 / 20 | 6.52 | 0 |
| Scout | 814 / 98 | 25.83 | 82 |
| Sniper | 712 / 96 | 22.28 | 64 |
| Soldier | 731 / 83 | 30.28 | 40 |
| Spy | 598 / 60 | 21.31 | 37 |
| Wheatley | 219 / 12 | 12.66 | 34 |

Totals: 12,728 rows, **7,287 train + 900 holdout = 8,187 selected**, zero selected
paths under `mvm/`. Source-duration counts are **not** exact post-slicing sampler
counts: preprocessing can split clips, and the sampler uses actual float32 WAV
byte sizes. T6.50 must report effective rows from that stage, not subtract this
table's count and call it measured training exposure.

#### Actual training chain

1. `mapping/rvc_dataset.py:stage_one` decodes source audio to mono 48 kHz PCM16.
   It validates format/duration and records hashes; it does not remove source
   music, foley, reverb or additional speakers.
2. `run/rvc_step.py` supplies only the speaker's `train/` directory to the
   third-party preprocessor. Merely including holdout data in a dataset fingerprint
   is not evidence of training leakage.
3. Vendored `train/preprocess.py` applies a fifth-order 48 Hz high-pass, silence
   slicing at -42 dB with 1,500 ms minimum length / 400 ms interval / 500 ms
   retained silence, and overlapping chunks (default 3.7 s, overlap 0.3 s).
   It blends 75% peak-normalized audio with 25% original amplitude and writes
   float32 training WAVs plus 16 kHz feature-extraction audio. This is amplitude
   conditioning, **not noise cleanup**; background effects can survive it.
4. RMVPE supplies F0; HuBERT supplies v2 768-dimensional content features.
   `write_filelist()` gives every row speaker ID **0**, including Mann Brothers.
   That model is explicitly trained as one identity despite mixed-speaker input.
5. The pretrained v2 48 kHz recipe records learning rate 0.0001, AdamW betas
   0.8/0.99, seed 1234, decay 0.999875, and segment size 17,280 samples (0.36 s).
   Requested batch 32 is reduced for small corpora: recovered effective batches
   include Blutarch 29, Bombinomicon 15, Redmond 22 and Mann Brothers 5. Do not
   mistake the configuration's generic `epochs=20000` field for the invoked
   `total_epoch=40`, or the requested batch for the effective batch.
6. The network trains to reproduce source audio; it receives no Hungarian text or
   translation corpus. Cross-language preservation comes from the content/pitch
   representation and pretrained model, and must be tested on actual Hungarian
   input. Training on English sources is not by itself an error or a reason to
   invent a Hungarian training set.
7. Index building uses the experiment's extracted feature directory and the
   adapter requests `single` mode. Features from a short clip can enter retrieval
   even if that clip is dropped by the neural training sampler. Dataset, effective
   training rows and retrieval vectors are three distinct quantities.
8. The adapter exports the final epoch model. There is no demonstrated
   held-out/perceptual selection of the best checkpoint; forty epochs are a
   recorded recipe, not proof of an optimal per-speaker training duration.

#### Remaining errors and limitations worth fixing

- **Wrong training identity for dialogue:** the Mann Brothers model and index
  combine speakers under ID 0. More epochs cannot repair absent turn ownership.
  Use T6.70–T6.72 instead of retraining the same mixed model.
- **Contamination is not filtered by a speech manifest label:** the two cited
  Wheatley music/foley clips are included. A clean-sounding neural output has not
  been established merely because input files are valid WAVs. Use T6.68/T6.69
  only after locating whether that material affects references, conversion or
  source-derived measurements.
- **Effective training data is overstated:** `write_filelist()` silently skips
  missing feature/F0 products; preprocessing checks require nonempty directories,
  not complete per-source reconciliation; the sampler then drops short rows.
  Record each transformation's accepted/excluded source identity and reason,
  failing unexplained partial extraction rather than silently training a subset.
  This extends T6.50's existing effective-count task, not a new training recipe.
- **The round-trip gate is a small self-consistency diagnostic:** by default it
  selects the first three sorted train clips and two sorted holdouts. It
  transcribes each English original and its converted output, then compares the
  two recognizer strings, with index 0 scored and index 0.5 also recorded.
  It does not compare independent verified English truth, Hungarian speech,
  performance range, or separate dialogue speakers. It can pass despite
  transcription substitutions in individual clips because it uses aggregate
  similarity. Stored recognizer text is not independent proof of audible errors,
  but illustrates exactly what the gate measures.
- **Five clips are not five independent contexts:** joining stored gate names to
  current manifest groups found Wheatley's three train probes in one group,
  Mann Brothers' and Sniper's three in two groups, and Blutarch's two holdouts
  in one group. This does not prove train/holdout leakage. It limits coverage and
  motivates a separate versioned production panel (T6.83), retaining the frozen
  gate's historical meaning.
- **Training identity omits external training code/runtime:** current retraining
  dependencies are only `run/rvc_train.py`, `run/rvc_step.py` and the two
  pretrained weights. Vendored trainer/preprocessor/feature/index code and runtime
  changes can therefore escape that identity. The existing migration machinery
  must be hardened via T6.48 and extended via T6.82 rather than replaced or used
  to force all models to retrain.
- **Index identity is under-recorded:** 17 canonical records lack a top-level
  index hash. The index builder shuffles with NumPy without an explicit seed and
  conditionally uses randomized clustering; it can reuse an existing added index
  by filename. Current indexes are nonempty and all are below 200,000 vectors,
  so no claim is made that clustering or an empty index caused today's failures.
  Bind actual index bytes and the source-feature recipe; never infer index identity
  from the model weight hash or rely on mtime as a quality provenance key.

**What not to conclude:** neither low/high training loss, a fixed epoch count,
the presence of official pretraining nor a successful English round-trip proves
near-original Hungarian quality. Conversely, the owner's bad final take does not
prove its RVC weights need replacement. If identical raw Hungarian degrades only
after conversion even with clean routing/index controls, compare retained
checkpoints or one justified candidate on a predeclared panel. Stop when the
candidate fails to improve the targeted defect or damages positives; do not run
an open-ended epoch, pitch or model search.

## 5. Controlled experiment protocol

### 5.1 Freeze a diagnostic set before tuning

Use all 176 judged IDs as the historical regression set, retain all 34 positives,
and preserve missing/contradictory judgments explicitly. Begin expensive synthesis
on a small stratified subset, not the full 11,933-line corpus. Include:

- Wrong-language: `ENGIN-0217`, `SCOUT-1721`, `PAULI-0335`.
- Repetition: `BLUTA-0045`, `REDMO-0019`.
- Suspicious routing: the six listed non-robot-tree MvM examples.
- Genuine normal/giant robots, Bot Worker, Pyro, and positive base identities.
- Echo/noise voices, both contaminated Wheatley examples, short consonant-heavy
  barks, longer speech, questions, exclamations, singing and breathing.
- Mann Brothers scenes covering distinct speakers and difficult turn boundaries.

Choose representative positives from the TSV before seeing experiment outcomes.
Use held-out, previously unreviewed lines across affected speakers for final
generalization; do not tune and declare success on the same handful of examples.

### 5.2 Capture the actual chain

For every take, record line ID and source hash; translation/direction hashes;
reference IDs, order, transcripts and hashes; runtime/model/spec identities;
effective request options and attempt seed; RVC weights/index/parameters;
routing/variant recipe; mastering/encoding settings; hashes and metrics for each
stage; limit/failure flags; and final output hash.

Use existing ledger/schema and provenance mechanisms where possible. Add
reviewable schema/migrations only when needed. Human judgments must also survive
loss of the database as tracked text. Do not introduce a second database or save
audio bytes inside SQLite. Verify that every quality-relevant change invalidates
resume evidence and downstream content-addressed results.

Have the experiment runner expose synchronized listening comparisons for:

```text
original EN -> raw Drama HU -> post-RVC -> post-variant
            -> mastered PCM -> decoded final output
```

Reference/source listening is a separate control. If a historical intermediate
is unavailable, say so. A fresh seed-matched rerun is not the original take.

### 5.3 Compare one factor at a time

| Experiment | Hold fixed | Vary | Decision evidence |
|---|---|---|---|
| Routing | Same raw/post-RVC audio | Current versus source-verified variant | Correct identity and absence of unwanted robotization |
| Reference exclusion | Prompt, runtime, seeds, reference count where possible | Leaking versus independent reference pack | Foreign words/repetition and identity across affected plus control lines |
| Sampling | Prompt, references, backend, seeds, chunking | top-k 30 vs 4097 | Stalls, limit hits, word errors, identity, acting |
| Chunking | Winning or retained sampling, same inputs | Engine chunk 200 vs 128 | Boundary continuity, repeats, long pauses, truncation |
| RVC retrieval | Identical raw WAV, model, pitch, protect | Index 0 vs 0.75 | HU phonemes/endings versus identity and noise |
| RVC protection | Retrieval active, same raw WAV | 0.33 vs 0.1 vs 0.0 | Unvoiced consonants/breaths without identity regression |
| Source preparation | Same synthesis/conversion recipe | Clean selection, original, targeted cleanup | Artifact removal without linguistic/identity damage |
| Acting | Same text, references, runtime | One verified direction/event treatment | Native question/exclamation/event delivery |
| Mastering | Same pre-master WAV | Current versus measured candidate policy | Timing, endings, perceived level and final decoded peaks |

For stochastic synthesis, start with three predeclared seeds per condition and
retain failures, not just the best take. This is a screening design, not proof of
statistical significance. Expand paired evaluation only when the result justifies
it. RVC/DSP comparisons should reuse identical upstream waveforms rather than
introducing avoidable synthesis variation. Test interactions only after main
effects are understood.

### 5.4 Listening and acceptance

Blind/randomize A/B presentation when practical. Separate identity, Hungarian
pronunciation, textual completeness/language, acting, timing, and background
artifacts. The P.835 separation of speech quality, background and overall quality
is useful, but this project also needs character-specific and Hungarian axes.
Use level-matched playback to judge identity/artifacts; separately audition actual
delivery levels when evaluating mastering. Preserve both judgments.

Diagnostic comparisons are distinct from the established owner-facing sign-off
format: **one Hungarian take plus its English original per card, explicit `ok`
only**. Preserve that format unless the owner asks to change it. Expected lexical
accuracy applies to text-bearing speech; textless Pyro/nonverbal material needs
its declared event and ear-only acceptance basis instead.

Proposed minimum promotion conditions, to agree with the owner before acceptance:

- Exact source/target/voice routing is accounted for; no unexplained target leaks.
- No wrong-language spans, repeated/omitted phrases, truncated endings or wrong
  speaker turns in the acceptance set.
- Known Hungarian articulation failures are corrected by native listening, not
  merely by a permissive character score.
- Positive controls have no material identity/performance regression.
- Intended robot/mask effects resemble appropriate originals while preserving
  intelligibility; base voices are not processed as robots.
- Timing/loudness bounds are calibrated by line type and tested on final encoding.
- Improvements repeat on held-out lines and the actual production configuration.
- Owner review is bound to final audio/model/configuration identities.

A numerical aggregate cannot compensate for a critical language, ownership or
truncation failure. Preserve per-axis results and uncertainty. Do not promise a
universal automatic accept threshold before calibration.

## 6. Ordered implementation handoff

These are proposed bounded tasks, not executed changes. Extend existing domain
files and their existing tests rather than creating versioned duplicates. Each
task ends with a focused regression test, reproducible experiment where applicable,
reviewed diff, Agent Memory evidence and a small commit. An experiment driver
should expose its actual CLI only after implementation; no nonexistent command
below is presented as executable today.

### 6.1 Dispatchable tasks, prerequisites and proof targets

`WORK.md` is the execution authority. Its original broad T6.53 has been decomposed
with the owner's permission; this table explains the corresponding bounded scopes.
The test module names below already exist except the explicitly proposed new
compositor test. Extend them with the named regressions; passing the old suite
alone does not prove a newly specified requirement. Use the repository environment:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python -m unittest qa.test_generate_dub
```

Replace the final module list with the task's relevant existing modules. A real
audio experiment also needs its frozen inputs, effective configuration and owner
or native-listener evidence; unit tests cannot provide that result.

| Task | Primary write scope / prerequisite | Focused proof and exit condition |
|---|---|---|
| T6.53 | Existing `qa/audition_verdicts.py`/selection integration; add tracked defect-selection data only if needed | `qa.test_audition_verdicts`, `qa.test_sample_selection`; exactly 176 original judgments remain bound, positives retained, missing/conflicting labels remain unresolved |
| T6.54 | `qa/signoff.py`, `run/generate_dub.py`, relevant graph evidence; after evidence scope is established | `qa.test_signoff`, `qa.test_generate_dub`, `qa.test_catalog_db`; known rejected configuration blocked, new unauditioned recipe pending, model-level acceptance never manufactured from card labels |
| T6.55 | `run/rvc_readiness.py`, `run/generate_dub.py`, existing acceptance helper domain | `qa.test_rvc_readiness`, `qa.test_generate_dub`; both callers give the same outcome for stale criteria/changed bytes/donor/ear-only fixtures |
| T6.56 | `pipeline/voice_synth.py`, `run/generate_dub.py`, recipe/ledger integration | `qa.test_generate_dub`, `qa.test_drama3_binding`, `qa.test_rvc_convert`; changing one effective input makes only its dependent output stale; unchanged recipe and matching bytes resume |
| T6.57 | Adapter/binding/synthesis result metadata and existing audition view | `qa.test_drama3_adapter`, `qa.test_generate_dub`, `qa.test_audition`; one bounded take exposes each stage/hash and actual retry seed; missing historical stage is not fabricated |
| T6.58 | `pipeline/drama3_adapter.py`, `pipeline/voice_synth.py`, generation rejection propagation | `qa.test_drama3_adapter`, `qa.test_generate_dub`; valid WAV plus reached_limit cannot be finalized; preview can expose failure without approval |
| T6.59 | `mapping/variant_profiles.py`, source-verified mapping data | `qa.test_variant_profiles`; enumerate and review changed assignments over all active paths, retaining actual robots, Pyro and competitive routing |
| T6.60 | `mapping/reference_set.py`, generator per-target reference plumbing | `qa.test_spike_drama3`, `qa.test_generate_dub`, `qa.test_accent_directions`; exact and alias duplicate exclusion, deterministic replacement, explicit sparse-pool outcome |
| T6.61 | `qa/verifier.py` and shared text normalization only | `qa.test_verifier`, `qa.test_audio_qa`; accented words differ, punctuation normalization remains sane, missing endings are visible without declaring ASR infallible |
| T6.62 | `qa/verifier.py` pitch feature semantics | `qa.test_verifier`; ratio 1 robot counterexample repaired, unreliable/unvoiced metrics yield honest review rather than arbitrary pitch success |
| T6.63 | Existing synthesis experiment/request integration; after trace, limit and reference fixes | Frozen paired top-k trial, three seeds per condition for screening; retain all failures; promote only a repeated audible gain with controls intact |
| T6.64 | Same experiment domain; after fixed sampling, only when long/chunked failures remain | Engine 200/128 comparison with serialized option proof; no redundant sweep when failure is demonstrably downstream of TTS |
| T6.65 | Existing RVC experiment/conversion integration; identical raw inputs from trace | `qa.test_rvc_convert`, `qa.test_rvc_seed`; paired index comparison, then active-retrieval protection only; stop if the targeted error already exists unchanged upstream |
| T6.66 | `mapping/variant_profiles.py`, existing robot audition integration; after T6.59/T6.62 | `qa.test_variant_profiles`; fixed upstream input separates pitch/filter effects; native review across actual normal/giant identities, no base-voice regression |
| T6.67 | Bot Worker mapping/diagnostic selection; after stage trace and corrected routing | Eight original IDs plus source controls, explicit owner decision; no new own-model training without a changed, feasible data hypothesis |
| T6.68 | `mapping/reference_set.py`, `mapping/train_manifest.py`, source-annotation data | `qa.test_train_manifest`, `qa.test_spike_drama3`; inspected contamination linked to exact source/reference/training use; audit affected groups, not an unbounded manual listen to all input |
| T6.69 | One justified preprocessing adapter and dataset/reference integration; only after localized source defect | `qa.test_rvc_dataset` plus same-source dry/processed listening; stop if clarity gain comes from deleting consonants or character effects |
| T6.70 | Proposed `mapping/dialogue_turns.tsv` and validation in its owning mapping domain | All 28 scenes accounted for, spans ordered/bounded, speaker confidence explicit, ambiguous turns blocked; source/owner listening required |
| T6.71 | Proposed `pipeline/audio_composition.py`, `qa/test_audio_composition.py` | PCM fixtures verify exact offsets, gap/overlap semantics, missing-turn rejection and format conversion; no game names in component contract |
| T6.72 | Mapping turn adapter, `pipeline/voice_synth.py`, generator routing; after T6.70/T6.71 | `qa.test_generate_dub`, `qa.test_train_manifest`; each turn uses declared model/ref identity, mixed dialogue excluded from solo pools, final scene audition |
| T6.73 | Mapping performance-cue domain, `pipeline/synthesis_request.py` and binding | `qa.test_synthesis_request`, `qa.test_drama3_binding`; anchored events appear in the right position, no spoken direction text, text edits invalidate anchors |
| T6.74 | Existing audition/experiment integration; after serialized cues | Same Heavy/Scout/Sniper and question/exclamation anchors, no full-corpus tagging by guess; accept only demonstrated performance improvements |
| T6.75 | `qa/asr.py`, `qa/audio_intel.py`, `qa/verifier.py`; declared dependency bootstrap if needed | `qa.test_asr`, `qa.test_verifier`; compare defect-specific false accepts/rejects on held-out audio, preserving diacritics and independent transcription |
| T6.76 | `pipeline/audio_mastering.py` trimming domain | `qa.test_audio_mastering`; quiet final consonant, breath, meaningful pause and noise-only fixtures plus audible spot-check |
| T6.77 | Mastering timing and generator call integration; source slot verified | `qa.test_audio_mastering`, `qa.test_generate_dub`, `qa.test_timing_budget`; target_seconds reaches intended call, over-limit stretch stays review, no clipped words |
| T6.78 | Mastering measurement/level domain and final QA | `qa.test_audio_mastering`, `qa.test_audio_qa`; tiny bark/noisy reference and decoded-peak fixtures, original-relative level listening |
| T6.79 | `run/generate_dub.py`, final `qa/audio_intel.py`/verifier integration; after agreed policy | `qa.test_generate_dub`, `qa.test_audio_intel`; encoded artifact damaged after pre-QA is rejected, its final hash binds the verdict, fallback formats cannot bypass checks |
| T6.80 | CLI/supervisor/graph launch policy; after calibrated verifier and final QA | `qa.test_generate_dub`, `qa.test_dub_supervisor`, `qa.test_step_dispatch`; every production invocation enforces policy without a magic flag, previews remain distinct |
| T6.81 | Only affected `translation/<speaker>.tsv` rows after contextual decisions | `qa.test_verify_translation` plus translation validator and actual slot-fit listening; source IDs/other rows unchanged, six explicit requests resolved and new critiques adjudicated |
| T6.82 | `run/rvc_retrain.py`, provenance/identity integration; T6.48 first | `qa.test_rvc_retrain`, `qa.test_rvc_migration`, `qa.test_rvc_provenance`; external-code/index recipe change detectable, unchanged completed model preserved through migration |
| T6.83 | Existing `qa/rvc_roundtrip.py`/production QA domains and mapping probe data | `qa.test_rvc_roundtrip`, `qa.test_rvc_readiness`; old gate still reproducible, new HU panel source-group-disjoint and production-parameter-bound; no automatic metric presented as owner acceptance |

**Small data contracts to settle before implementation:**

- Defect selection should reference original feedback IDs and hashes, distinguish
  `owner-observed` from `research-hypothesis`, and never copy a guessed verdict
  into the immutable TSV. Limit the first synthesized subset to at most 12
  deliberately chosen lines; keep the full regression manifest frozen separately.
- A dialogue turn needs `line_id`, ordered `turn_id`, source start/end, voice owner,
  Hungarian span, gap/overlap policy and verification status. Character names and
  source context live in mapping; the compositor receives already resolved audio
  and timing. No turn may silently inherit an alternating speaker guess.
- A performance cue needs line/text identity, event/direction, word/span anchor,
  and source/owner evidence. Rendered syntax belongs to the engine adapter; do not
  store engine-specific spelling hacks as Hungarian lexical truth.
- A stage record needs producer recipe identity, input/output hashes, actual
  options/seeds and completion/failure state. It references generated audio,
  rather than storing bytes or introducing a second authoritative ledger.

### 6.2 Avoiding wasted effort and dead ends

**Shortest useful route, subject to owner priority:** establish the small frozen
subset and actual stage trace; fix the reproduced deterministic routing/reference/
verifier/limit/resume problems; render that subset once through the corrected
observable chain; then pursue only the stage-localized experiment branches.
T6.81's explicit translation requests can be reviewed independently. Do not make
all remediation tasks a prerequisite to hearing the first corrected diagnostic take.

| Tempting detour | Why it wastes effort | Required next evidence |
|---|---|---|
| Retrain all speakers immediately | Most current canonical weights already use corrected pretrained training; DSP, text and prompting can independently ruin them | Same raw HU is acceptable before RVC and degraded after it, with inference/data controls held fixed |
| More epochs for Mann Brothers | All turns still share speaker ID 0 | Verified per-turn ownership and separate voice routing |
| Tune RVC protect at index 0 | The restored and original feature streams coincide | First establish an active-retrieval effect |
| Adopt top-k 4097 from a documentation sentence | Runtime versions conflict and quality effects may differ | Pinned paired experiment with all failed seeds retained |
| Introduce an official 48 GB backend on the 24 GB host as the first step | Feasibility is unproven and it changes many factors | Documented feasible runtime/hardware plan after cheaper local controls fail |
| Denoise every source | Music, reverb, intentional effects and fricatives are different signals | Localized contamination plus same-source speech-preservation controls |
| Force-align expected HU and declare pronunciation fixed | Alignment is conditioned on the supplied words | Independent transcription and native listening |
| Rewrite all frozen translations automatically | Can destroy reviewed content and its identity, and conflates text with synthesis failure | Stable-ID contextual proposals and bounded owner-reviewed changes |
| Recreate T6.39 or the existing workflow graph | Those implementations already exist | Freshly identified remaining gap and focused regression |
| Optimize RVC throughput before the path sounds right | Produces rejected output faster and can alter seeded behavior | Accepted recipe plus representative measured load/inference split |
| Tune solely to the 176 historical cards | Overfits known failure samples | Frozen positive controls and unseen source-group-disjoint validation |

For each experiment, predeclare the hypothesis, maximum initial take count,
unchanged controls, defect-specific outcome and stop rule. Begin with the small
subset and at most three seeds per arm; expand only when the paired result
justifies it. A negative result is useful evidence, not permission for an unlimited
reroll or broad parameter grid. Do not set a universal quality threshold from
these observational counts. Escalate only a concrete unresolved question to the
owner; there is no promised technical shortcut to native/perceptual acceptance.

### Phase A — Freeze evidence and expose lineage

**Files:** `run/generate_dub.py`, `pipeline/drama3_adapter.py`,
`pipeline/drama3_binding.py`, existing catalog/schema and audition/verifier modules
as required after inspecting their contracts.

**Deliverable:** one diagnostic take exposes every stage identity and effective
request, including actual seed, reference pack, index hash and limit flag.
Preserve the feedback TSV unchanged; derived defect labels retain original IDs.

**Proof:** schema round-trip/rebuild where changed; a fixture shows downstream
invalidation when reference, RVC index/protect, DSP, or mastering parameters change;
a valid-WAV limit-hit fixture cannot be accepted as complete. A supported viewer
can compare stages without treating intermediates as finished `output/`.

**Stop condition:** unknown lineage prevents causal claims about old audio. Record
the unknown and establish a new reproducible baseline instead of reconstructing
history from guesses.

### Phase B — Repair deterministic routing and verifier semantics

**Files:** `mapping/variant_profiles.py`, `mapping/reference_set.py`,
`run/generate_dub.py`, `qa/verifier.py`, relevant existing QA tests/mappings.

**Deliverable:** source-verified distinction between MvM context and robot identity;
target/alias exclusions on the default reference path; accent-preserving QA;
correct pitch comparison semantics and explicit missing/unreliable-F0 handling.

**Proof:** table-driven routing tests include the six suspicious reviewed examples,
actual normal/giant paths, competitive paths, Pyro and Bot Worker. Reference tests
cover all eight overlaps and sparse-pool behavior. QA tests distinguish accented
forms and ensure ratio 1 is not flagged as missing robot shift solely for being 1.
Recompute all active routing counts and review every changed assignment.

**Audio gate:** paired comparisons on affected IDs plus positive controls. Code
correctness alone does not close the owner-observed identity problem.

### Phase C — Isolate raw synthesis and runtime behavior

**Files:** `pipeline/synthesis_request.py`, `pipeline/drama3_binding.py`,
`pipeline/drama3_adapter.py`, existing synthesis test/experiment integration.

**Deliverable:** pinned, repeatable top-k and chunk-size comparisons; explicit
limit handling; supported direction/language syntax preserved.

**Proof:** serialized requests match declared options; same-backend reproducibility
is measured; all seeded failures are counted; owner/native evaluation compares
raw Drama pronunciation and language before RVC. Promote no setting on a single
fortunate take. If neither setting helps, retain the baseline and investigate
references/runtime parity rather than endlessly rerolling.

### Phase D — Validate actual conversion and source data

**Files:** `pipeline/voice_synth.py`, `pipeline/rvc_convert.py`, readiness/gate
integration, `mapping/train_manifest.py`, `mapping/rvc_dataset.py` when evidence
requires dataset changes.

**Deliverable:** controlled index/protect comparisons and production-configuration
readiness evidence. A source cleanup or retraining proposal must identify the
localized failure it addresses.

**Proof:** reuse identical raw WAVs; report index/model hashes and parameters;
measure phoneme/ending preservation and identity independently; test held-out
groups. If retraining is justified, validate pretrained initialization, exclusions,
group leakage, candidate lineage and candidate adoption before replacement.

### Phase E — Route dialogue and explicit performance

**Files:** `mapping/reference_set.py`, `mapping/train_manifest.py`, relevant
mapping data, `pipeline/synthesis_request.py`, `pipeline/voice_synth.py`,
`run/generate_dub.py`; a flat reusable composition domain if truly needed.

**Deliverable:** verified ownership for all 28 Mann Brothers recordings, per-turn
conversion/composition, and explicit performance handling for prioritized singing,
breathing and expressive lines. Keep TF2 names and turn policy out of `pipeline/`.

**Proof:** every HU span has a source-grounded owner and sequence; no guessed
alternation; complete scenes retain timing and identity; owner review of difficult
turns/impersonations. Singing/breathing behavior must be demonstrated through the
actual runtime, not inferred from a supported tag name.

### Phase F — Wire timing, mastering and final-output QA

**Files:** `pipeline/audio_mastering.py`, `run/generate_dub.py`,
`qa/audio_intel.py`, `qa/audio_qa.py`, `qa/verifier.py`, final QA orchestration.

**Deliverable:** measured timing targets by content type, calibrated loudness,
consonant-safe trimming, explicit fallback policy, decoded final-audio QA.

**Proof:** fixtures retain quiet endings/breaths and intentional pauses; stereo/
sample-format cases cannot bypass required checks; encoded MP3/WAV measurements
are associated with final hashes. Listening confirms no new length-contrast,
acting, clipping or slot-fit regressions.

### Phase G — Generalization, owner acceptance, then incremental production

**Files:** existing audition/signoff, coverage, ledger and workflow modules;
`WORK.md`/`DONE.md` only when work is actually proven.

**Deliverable:** frozen benchmark results plus unseen affected targets, fresh
owner-reviewed final takes, and readiness that distinguishes engineering pass
from perceptual acceptance. Administrator and Pyro blockers remain explicit.

**Proof:** no critical regressions; final hashes match sign-offs; restarting the
runner skips valid outputs and regenerates stale ones; coverage reports honest
pending/failed states. Only then expand batches toward the full corpus and verify
installable path/format equivalence through the normal workflow. Preserve trained
models, ledger and authored translation rather than resetting them for convenience.

## 7. Hardware, runtime parity and performance

Observed GPU: NVIDIA RTX 3090 Ti, **24,564 MiB**, driver 615.78.08. The official
Fish installation documentation states at least 48 GB for Drama 3 FP8. A full
official-runtime parity test is therefore conditional on a feasible documented
configuration or suitable hardware; it is not an immediate local drop-in.

Use the installed pinned port for the initial controlled experiments. If raw TTS
remains defective after reference/sampling controls, investigate a pinned newer
port or feasible official baseline, one at a time. Treat differences as backend
experiments with identical text/reference inputs, not seeded waveform equivalence.
Any new dependency/model download is an explicit resumable, checksum-verified
bootstrap step into `thirdparty/`, never an implicit mid-run download.

Once quality is demonstrated, measure wall time, real-time factor, peak memory,
retries and accepted outputs per hour. Reuse reference features and unchanged
stage outputs where their full identities match. Optimize batching/offload only
with regression comparisons because backend changes may alter seeded audio.
Do not quote a full-corpus runtime estimate without measured representative short,
long, multi-turn and failure-retry workloads.

## 8. Reproduction snippets for key research facts

Run from `/private/tf2hu`; these checks do not synthesize or retrain. The assertions
describe the research baseline and are expected to change after genuine fixes.

### Feedback integrity and active variant census

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python - <<'PY'
import csv
import hashlib
from collections import Counter
from pathlib import Path
from mapping.path_map import DROPPED_TRANSLATED_IDS
from mapping.variant_profiles import resolve_line_dsp_variant

p = Path('qa/owner_feedback_2026-10-27.tsv')
with p.open(encoding='utf-8', newline='') as stream:
    feedback = list(csv.DictReader(stream, delimiter='\t'))
print('feedback', len(feedback), Counter(r['verdict'] for r in feedback))
print('sha256', hashlib.sha256(p.read_bytes()).hexdigest())
totals, suspect = Counter(), Counter()
for source in sorted(Path('translation').glob('*.tsv')):
    with source.open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            if row['id'] in DROPPED_TRANSLATED_IDS:
                continue
            variant = resolve_line_dsp_variant(row['path'], speaker=source.stem)
            totals[variant] += 1
            if (variant.startswith('mvm') and not row['path'].startswith('mvm/')
                    and source.stem != 'bot_worker'):
                suspect[source.stem] += 1
print('active variants', totals)
print('outside robot tree', sum(suspect.values()), suspect)
PY
```

### Target/reference overlap and verifier counterexamples

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python - <<'PY'
import csv
from pathlib import Path
from mapping.reference_set import PRODUCTION_SPEAKERS, select_reference_clips
from qa.verifier import _normalize, compute_composite_badness
from qa.audio_qa import token_similarity

paths = {}
for source in Path('translation').glob('*.tsv'):
    with source.open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            paths[f'{source.stem}:{row["id"]}'] = row['path']
refs = {s: {r.clip_id for r in select_reference_clips(s, 3)}
        for s in PRODUCTION_SPEAKERS}
with Path('qa/owner_feedback_2026-10-27.tsv').open(encoding='utf-8', newline='') as stream:
    for row in csv.DictReader(stream, delimiter='\t'):
        if paths[row['id']] in refs[row['speaker']]:
            print('overlap', row['id'], paths[row['id']])
print('accent collapse', _normalize('kész') == _normalize('kesz'))
print('ending similarity', token_similarity('futárt', 'futár'))
metrics = dict(speaker='scout', negative_control_margin=.5, identity_ratio=1.,
               paired_en_hu_cosine=1., en_self_speaker_margin=.5,
               duration_ratio=1., is_mvm=True, f0_ratio=1.)
print('matched robot pitch', compute_composite_badness(metrics))
PY
```

### Acceptance divergence, production defaults and ignored profile hash

The last probe below isolates the resume predicate with mocks; it is not an audio
generation result or a claim that the fabricated line exists in the corpus.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python - <<'PY'
import csv
from pathlib import Path
from unittest.mock import patch
from pipeline.synthesis_request import Reference
from run.generate_dub import plan_speaker, _build_parser, _refs_hash
from run.rvc_readiness import readiness
from run.dub_supervisor import resume_command

for speaker in ('administrator', 'bot_worker'):
    plan = plan_speaker(speaker, require_rvc=True)
    status = readiness(speakers=[speaker])[0]
    print(speaker, 'planner', plan['rvc_ready'], plan['blocked_reason'],
          'inventory', status['ready'], status['blocked_reason'])
args = _build_parser().parse_args([])
print('CLI', args.use_rvc, args.verifier_mode, args.identity_gate)
print('supervisor', resume_command())
with Path('qa/audition_signoff.tsv').open(encoding='utf-8', newline='') as stream:
    print('formal_signoffs', len(list(csv.DictReader(stream, delimiter='\t'))))
refs = (Reference(audio_path='input/sound/vo/diagnostic.wav', text='Reference.'),)
row = dict(line_id='PROBE-1', rel_path='diagnostic.wav', line_hash='current-line',
           voice_speaker='scout', variant='base')
old = dict(line_hash='current-line', refs_hash=_refs_hash(refs), rvc_model_hash=None,
           profile_hash='deliberately-obsolete-profile', output_sha256='mock-output')
with patch('mapping.reference_set.references_for', return_value=refs), \
     patch('run.generate_dub.load_speaker_lines', return_value=[row]), \
     patch('run.generate_dub._resume_evidence_matches', return_value=True):
    result = plan_speaker('scout', require_rvc=False,
                         model_store=Path('thirdparty/tmp/nonexistent-research-model-store'),
                         ledger={'scout': {'PROBE-1': old}})
print('obsolete_profile_counted_complete', result['completed_lines'])
PY
```

### Canonical training records and actual model/index integrity

This reads canonical external model bundles only. It does not inspect staging,
train, promote, or write anything to the model store. Run with the installed RVC
environment because it supplies FAISS.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/rvc_env/bin/python - <<'PY'
import csv
import hashlib
import json
from pathlib import Path
import faiss

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

with Path('mapping/train_manifest.tsv').open(encoding='utf-8', newline='') as stream:
    rows = list(csv.DictReader(stream, delimiter='\t'))
fine_tunes = 0
for provenance in sorted(Path('/prod/audiomodels/tf2hu').glob('*/provenance.txt')):
    root = provenance.parent
    record = json.loads(provenance.read_text(encoding='utf-8'))
    recovery = record.get('recovered_training') or {}
    settings = recovery.get('settings') or {}
    fine_tunes += bool(record.get('pretrained') or recovery.get('pretrained'))
    index = faiss.read_index(str(root / 'index.faiss'))
    actual_index = digest(root / 'index.faiss')
    train = [r for r in rows if r['speaker'] == root.name and r['role'] == 'train']
    print(root.name, 'model_matches', digest(root / 'model.pth') == record['model_hash'],
          'vectors', index.ntotal, 'dimensions', index.d,
          'index_hash_matches', record['index_hash'] == actual_index
          if record.get('index_hash') else 'unrecorded',
          'epochs', settings.get('total_epoch'),
          'batch', settings.get('train', {}).get('batch_size'),
          'manifest_train', len(train),
          'source_minutes', round(sum(float(r['seconds']) for r in train) / 60, 2))
print('canonical_pretrained_records', fine_tunes)
selected = [r for r in rows if r['role'] in ('train', 'holdout')]
print('selected', len(selected), 'mvm_selected',
      sum(r['path'].startswith('mvm/') for r in selected))
PY
```

## 9. Source register and applicability

Sources were consulted on 2026-10-27. Live documentation can move; pin revisions
before an implementation depends on it. A published capability is not a local
acceptance result.

| Source | What it supports / limitation |
|---|---|
| [Fish Audio Drama 3 technical report, v1](https://arxiv.org/html/2610.18010v1) | Appendix C language/duration/direction syntax; multi-reference cloning; revision/infill; expressivity caveats for automatic metrics. Not a Hungarian TF2 validation. |
| [Fish inference documentation](https://speech.fish.audio/inference/) | Official invocation and sampling behavior; repetition_penalty ignored in favor of built-in repetition-aware sampling. Defaults differ from bundled port documentation. |
| [Fish installation documentation](https://speech.fish.audio/install/) | Official hardware/runtime requirements, including 48 GB FP8 minimum. |
| [audio.cpp Drama documentation at observed commit](https://github.com/JarodMica/audio.cpp/blob/48e7e708259dce828b9ce4e669dbf5629d4fda73/docs/models/fish_drama3.md) | Port functionality and limitations. Compare against installed spec and separately hashed bundled documentation. |
| [Fish source at observed commit](https://github.com/fishaudio/fish-speech/tree/541566932abbaebcb0a40e562a1f846738383f38) | Version anchor for upstream investigation; not proof of installed runtime parity. |
| [RVC training instructions](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/wiki/Instructions-and-tips-for-RVC-training) | General model/data considerations; vendored implementation determines current index/protect semantics. |
| [WhisperX v3.8.6 alignment](https://github.com/m-bain/whisperX/blob/v3.8.6/whisperx/alignment.py) | Explicit Hungarian alignment-model mapping. |
| [Hungarian XLSR model card](https://huggingface.co/jonatasgrosman/wav2vec2-large-xlsr-53-hungarian/raw/main/README.md) | 16 kHz requirement and reported Common Voice WER/CER; not pronunciation ground truth. |
| [Whisper large-v3](https://huggingface.co/openai/whisper-large-v3) and [Trendency Hungarian model](https://huggingface.co/Trendency/whisper-large-v3-hu) | ASR comparison candidates; model-card results need corpus-specific validation. |
| [White & Mády, Speech Prosody 2008](https://www.isca-archive.org/speechprosody_2008/white08_speechprosody.html) | Hungarian phonological length and prosodic timing interaction. |
| [Hungarian phonology, consulted revision](https://en.wikipedia.org/w/index.php?title=Hungarian_phonology&oldid=1381931155) | Secondary phonetic reference for consonants and vowel quality/length; native listening remains essential. |
| [NARA-WPE](https://github.com/fgnt/nara_wpe) | Candidate late-reverberation processing, not universal cleanup. |
| [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) | Candidate full-band denoising; guard speech detail. |
| [Demucs](https://github.com/facebookresearch/demucs) | Music separation candidate; original repository declares it is no longer maintained. |
| [EBU loudness](https://tech.ebu.ch/loudness), [R128s1](https://tech.ebu.ch/publications/r128s1) | Metering and short-form considerations, not a mandate to master game barks to broadcast loudness. |
| [FFmpeg filter documentation](https://ffmpeg.org/ffmpeg-filters.html) | `rubberband`, `atempo`, `ebur128`, `loudnorm`; verify features in the installed binary. |
| [ITU-T P.835](https://www.itu.int/rec/T-REC-P.835/en) | Separate speech, background and overall subjective ratings; supplement with Hungarian/identity/acting axes. |

## 10. Open questions and decision boundaries

- Which exact historical takes have complete stage/reference provenance? Current
  selector behavior is not a substitute for historical hashes.
- How many of the 429 suspicious MvM assignments are semantically wrong after
  source adjudication? Which genuine robots need speaker-specific DSP?
- Does target exclusion reduce English leakage, and does top-k 4097 improve this
  pinned model/runtime without identity or acting regression?
- At which stage do each speaker's vowel, consonant, echo and repetition defects
  first appear? The same audible symptom can have different causes.
- Does retrieval improve enough identity to justify its linguistic/artifact cost?
  What configurations actually meet production acceptance per speaker?
- Can available clean solo sources support each voice, especially Bot Worker,
  Pyro and contaminated/mixed dialogue? Which deficits require owner decisions?
- Which supported Drama directions work reliably in this port for Hungarian
  singing, breaths, questions, accents and emphatic delivery?
- What duration and loudness tolerances preserve game timing and Hungarian
  phonological distinctions for each content class?
- What held-out benchmark and owner sign-offs justify reopening bulk production?

**Stopping rule:** if a bounded experiment does not improve the targeted defect,
record the negative result and move to the next causal hypothesis. Do not hide
failed seeds, regenerate completed translations, weaken QA until it passes, or
equate a successful command with an acceptable dub.
