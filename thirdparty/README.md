# `thirdparty/` — external dependencies

Every downloaded or installed third-party asset lives here:

- models (Hugging Face, TTS checkpoints, ASR models, aligners)
- Python virtual environments and libraries
- binaries and tools
- caches (`HF_HOME`, `TORCH_HOME`, `PIP_CACHE_DIR`, `TMPDIR`, ...)
- project-local tool data (Serena home, etc.)

Nothing third-party is installed system-wide or written outside this repository.
The directory contents are gitignored; this README documents the contract.

## Serena home

Serena runs with `SERENA_HOME=thirdparty/serena_home` so its config, logs,
memories and language-server data stay inside the repository with no hidden
`.serena/` directory. `qa/preflight.py --bootstrap` recreates the home from
`qa/tooling/serena_config.template.yml`.
