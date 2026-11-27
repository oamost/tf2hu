# RVC conversion chain, dashboard, repo layout (2026-11-27)

- Chain: `run/to_rvc_supervisor.sh` -> `run/to_rvc.sh`; markers in `<DATA>/state/to_rvc/`, log `/tmp/to_rvc.log`, live view `python -m run.to_rvc_status`. Resumable; stops before mastering/encode/install (owner approval needed).
- Owner decisions: RVC gate OFF (`RVC_GATE=1` re-enables), sweep stays, ONE RVC lane (2 lanes -> CUDA OOM, sweep peak ~13 GB), final QA by the owner on the dashboard at the very end.
- Gotchas found: 584 of 913 nonspeech rvc_only rows have an empty id -> `run/tts_batch.row_key` gives `NS-<sha1(path)[:10]>`; rvc_sweep must not write params from failed points (>= 90 % guard); tests must not read the real `state/` (rvc_batch params test broke once the sweep wrote heavy.json); never `pkill -f` with the script path in the same command (kills your own shell); don't edit a running bash script.
- Dashboard: `./review.sh` (start|stop|status), ASP.NET Core MVC + SQLite (`dashboard/`, `state/review/review.db`), front end `review.html`, no keyboard shortcuts. UI tested with Playwright in `thirdparty/pw_env`.
- Repo root has entry points only: `common/paths.py` (`from common import paths`), `requirements/*.txt`; no .py/.txt in root.
