Drama 3 V2, the new meters and lessons (2026-12-08).

- Our GGUF = Jmica/Drama-3-GGUF @17a5b40 (V1, the 2026-10-13 original weights). V2 = fishaudio/drama-3 rev 78e5ab7 (replaced 2026-10-29, no changelog),
  GGUF V2 on Jmica main (060acc8, 2026-11-05), same filenames/sizes/architecture. Evidence (tts-bench PR #26, EN/ES only, no Hungarian data): 909/912 repacked tensors differ,
  codec+tokenizer unchanged, English pacing was 38 % slower in the original weights (matches the hosted app now), a Spanish 'cap-hit runaway' went 27.9 s -> 7.4 s.
  => V2 plausibly fixes BOTH our problems (clips too long, generation_limit_reached). Local V2 download: thirdparty/drama3-gguf-v2/ (25.6 GB). Delete V1 only after V2 is verified on the 24 GB card.
- Our sampling is top_k=30, temperature 1.0, top_p 0.9 (pipeline/synthesis_request.py): top_k=30 is the default the audio.cpp author blames for silent takes (HF Space removes the cap).
- audio.cpp upstream offload numbers (RTX 5090, Q4_K): 26.99 GB RTF 0.195 full CUDA; 9.68 GB RTF 0.484 (text chunk 512); 7.78 GB RTF 0.521 (chunk 256); v0.9.4: 22.9 -> 6.5 GiB at RTF 0.42 with 8 pinned expert-cache slots. Ours: cpu_expert_layers=10 (~21 GB), expert_cache_size default 32.
- New meters: run/asr_alt.py (BuzzASR/hungarian, 85 % verdict agreement with Whisper-hu on 40 clips), ReDimNet2+ (removed unevaluated; the comparison run was stopped) (UTMOSv2 was measured and dropped: it scores shouted game audio below clean TTS, EN 1.84 vs HU 2.31, r=0.25 with -WER). Rule: adopt a meter only if it beats the old one on OUR clips.
- GOTCHA (cost a wrong result): speaker_sim.embed(cache_dir=None) falls back to the ECAPA cache, so a second embedder with cache_dir=None silently reuses ECAPA vectors. Always resolve cache dirs explicitly (_resolve_cache_dirs).
- GOTCHA: `nice VAR=x cmd` fails; use `nice -n 15 env VAR=x cmd`. DeepSeek free-tier cut-offs mid-task are common: commit per step.
- Disk: TensorBoard logs (63.6 GB) and the 2026-12-02 backup were deleted by owner decision; rule: what a newer model/version replaces gets deleted, not archived.
