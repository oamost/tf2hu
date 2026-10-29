-- Committed SQLite contract for state/tf2hu.db. The database is gitignored and
-- rebuilt from git-tracked input manifests, mapping and translation text; it is
-- an index and run ledger, never the sole copy of human judgement.
-- Connections must enable foreign_keys=ON (per connection); use WAL mode.
-- Rows contain identities, relationships, hashes and verdicts, never audio
-- bytes, model weights or log lines. Load source records in stable key order;
-- this schema deliberately has no wall-clock defaults.
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE "class" (
    slug TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE speaker (
    slug TEXT PRIMARY KEY NOT NULL,  -- mapping/roster.py: includes shared voices and sfx
    name TEXT NOT NULL,
    class_slug TEXT REFERENCES "class"(slug) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE INDEX speaker_class_idx ON speaker(class_slug);

CREATE TABLE voice_profile (
    profile_id TEXT PRIMARY KEY NOT NULL,
    speaker_slug TEXT NOT NULL REFERENCES speaker(slug) ON DELETE RESTRICT,
    profile_hash TEXT NOT NULL,  -- fingerprint of the git-tracked profile
    UNIQUE (speaker_slug, profile_hash)
) WITHOUT ROWID;

CREATE INDEX voice_profile_speaker_idx ON voice_profile(speaker_slug);

CREATE TABLE line (
    id TEXT PRIMARY KEY NOT NULL,  -- game-relative audio path, e.g. compmode/...mp3
    speaker_slug TEXT NOT NULL REFERENCES speaker(slug) ON DELETE RESTRICT,
    verdict TEXT NOT NULL CHECK (verdict IN ('translate', 'carry', 'asr', 'check')),
    source_crc32 TEXT NOT NULL CHECK (length(source_crc32) = 8),
    source_bytes INTEGER NOT NULL CHECK (source_bytes >= 0),
    seconds REAL CHECK (seconds > 0),
    english TEXT,
    text_source TEXT,
    voice_profile_id TEXT REFERENCES voice_profile(profile_id) ON DELETE RESTRICT
) WITHOUT ROWID;

CREATE INDEX line_speaker_idx ON line(speaker_slug, id);
CREATE INDEX line_profile_idx ON line(voice_profile_id);

CREATE TABLE context (
    line_id TEXT PRIMARY KEY NOT NULL REFERENCES line(id) ON DELETE CASCADE,
    delivery TEXT NOT NULL,
    situation TEXT NOT NULL,
    situation_source TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE translation (
    line_id TEXT PRIMARY KEY NOT NULL REFERENCES line(id) ON DELETE RESTRICT,
    hungarian TEXT NOT NULL CHECK (length(trim(hungarian)) > 0),
    tags TEXT NOT NULL DEFAULT '',  -- source corpus uses a literal tag string
    source_hash TEXT NOT NULL       -- hash of the git-tracked translation record
) WITHOUT ROWID;

CREATE TABLE glossary (
    term TEXT PRIMARY KEY NOT NULL,
    hungarian TEXT NOT NULL,
    source_hash TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE pronunciation (
    term TEXT PRIMARY KEY NOT NULL,
    rendering TEXT NOT NULL,
    source_hash TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE model (
    model_id TEXT PRIMARY KEY NOT NULL,
    voice_profile_id TEXT NOT NULL REFERENCES voice_profile(profile_id) ON DELETE RESTRICT,
    store_path TEXT NOT NULL UNIQUE
        CHECK (store_path LIKE '/prod/audiomodels/tf2hu/%'),
    model_hash TEXT NOT NULL,
    training_hash TEXT NOT NULL  -- provenance is also kept beside the weights
) WITHOUT ROWID;

CREATE INDEX model_profile_idx ON model(voice_profile_id);

CREATE TABLE "run" (
    run_id TEXT PRIMARY KEY NOT NULL,
    game_root TEXT NOT NULL,  -- discovered installation, not a fixed machine path
    game_index_hash TEXT NOT NULL,
    graph_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'passed', 'failed', 'blocked'))
) WITHOUT ROWID;

CREATE TABLE step_run (
    run_id TEXT NOT NULL REFERENCES "run"(run_id) ON DELETE CASCADE,
    step_name TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    parameters_hash TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    output_hash TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'passed', 'failed', 'blocked', 'skipped')),
    PRIMARY KEY (run_id, step_name)
) WITHOUT ROWID;

CREATE INDEX step_run_fingerprint_idx
    ON step_run(step_name, input_hash, parameters_hash, code_hash, status);

CREATE TABLE dependency (
    run_id TEXT NOT NULL,
    step_name TEXT NOT NULL,
    depends_on_step TEXT NOT NULL,
    PRIMARY KEY (run_id, step_name, depends_on_step),
    CHECK (step_name <> depends_on_step),
    FOREIGN KEY (run_id, step_name) REFERENCES step_run(run_id, step_name) ON DELETE CASCADE,
    FOREIGN KEY (run_id, depends_on_step) REFERENCES step_run(run_id, step_name) ON DELETE CASCADE
) WITHOUT ROWID;

CREATE INDEX dependency_upstream_idx ON dependency(run_id, depends_on_step);

CREATE TABLE take (
    take_id TEXT PRIMARY KEY NOT NULL,
    line_id TEXT NOT NULL REFERENCES line(id) ON DELETE RESTRICT,
    run_id TEXT NOT NULL REFERENCES "run"(run_id) ON DELETE RESTRICT,
    model_id TEXT REFERENCES model(model_id) ON DELETE RESTRICT, -- NULL for carry
    translation_hash TEXT, -- NULL for wordless carry
    parameters_json TEXT CHECK (parameters_json IS NULL OR json_valid(parameters_json)),
    audio_hash TEXT NOT NULL,
    output_path TEXT NOT NULL,
    UNIQUE (run_id, line_id, output_path)
) WITHOUT ROWID;

-- JSON only where each synthesis engine's per-line knobs have variable shape.
CREATE INDEX take_line_idx ON take(line_id, take_id);
CREATE INDEX take_run_idx ON take(run_id);
CREATE INDEX take_model_idx ON take(model_id);

CREATE TABLE qa_run (
    qa_run_id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL REFERENCES "run"(run_id) ON DELETE CASCADE,
    checks_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'passed', 'failed')),
    UNIQUE (run_id, checks_hash)
) WITHOUT ROWID;

CREATE TABLE qa_result (
    qa_run_id TEXT NOT NULL REFERENCES qa_run(qa_run_id) ON DELETE CASCADE,
    take_id TEXT NOT NULL REFERENCES take(take_id) ON DELETE RESTRICT,
    check_name TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('pass', 'fail', 'review')),
    detail_json TEXT CHECK (detail_json IS NULL OR json_valid(detail_json)),
    PRIMARY KEY (qa_run_id, take_id, check_name)
) WITHOUT ROWID;

-- JSON only where the detail payload varies with the kind of QA check.
CREATE INDEX qa_result_take_idx ON qa_result(take_id, qa_run_id);

CREATE TABLE install_map (
    line_id TEXT PRIMARY KEY NOT NULL REFERENCES line(id) ON DELETE RESTRICT,
    take_id TEXT NOT NULL UNIQUE REFERENCES take(take_id) ON DELETE RESTRICT,
    game_path TEXT NOT NULL UNIQUE, -- relative path inside the tf/custom overlay
    output_hash TEXT NOT NULL
) WITHOUT ROWID;

-- DEVELOPMENT_QUEUE_BEGIN
-- Development-queue progress state (D0.1). Idempotent, executed by
-- run/agent_queue.py QueueStore on a live state/tf2hu.db connection; the main
-- schema above is not re-run. Progress only: DONE.md remains the sole proof;
-- no audio bytes, model weights or log lines.
CREATE TABLE IF NOT EXISTS dev_task (
    task_id TEXT PRIMARY KEY NOT NULL,
    task_hash TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('claimed', 'working', 'verifying', 'reviewing', 'committing', 'tracking', 'complete', 'blocked')),
    base_commit TEXT,
    session_id TEXT,
    commit_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    detail TEXT
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS dev_provider (
    provider TEXT PRIMARY KEY NOT NULL,
    retry_after REAL,
    error TEXT
) WITHOUT ROWID;
