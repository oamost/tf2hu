# tf2hu agent notes

- Start every session by reading `README.md` (task table, data layout) and then `agent/STATE.md` (current state, running
  jobs, next steps). "Continue the work" means: resume from `agent/STATE.md`, do not restart finished tasks.
- Python: always `/data/project/tf2hu/thirdparty/venv/bin/python` (`python3` has no numpy/pytest). Run tools as `-m` modules from the repo root.
- Nothing generated or downloaded goes into the repo; all data lives under `paths.DATA` (`/data/project/tf2hu`).
- The GPU is shared with the local Qwen server; do not run Drama 3 / RVC GPU jobs without the owner's approval to stop Qwen.
- Keep `agent/STATE.md` (<= 80 lines) current after every step; mark README rows `kész` only after re-running the acceptance command yourself.
- Code, comments, commit messages in English; README and talking to the user in Hungarian.
