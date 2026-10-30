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

-- The 11-column translation scheme: id->line_id, path->line_id (line table
-- key), original_duration_sec->line.seconds (same measurement, full precision).
CREATE TABLE translation (
    line_id TEXT PRIMARY KEY NOT NULL REFERENCES line(id) ON DELETE RESTRICT,
    hungarian TEXT NOT NULL CHECK (length(trim(hungarian)) > 0),
    tags TEXT NOT NULL DEFAULT '',  -- source corpus uses a literal tag string
    tts_text TEXT NOT NULL DEFAULT '',  -- TTS-ready text (tags inlined); '' when not authored
    estimated_hu_syllables INTEGER NOT NULL DEFAULT 0,
    required_syllables_per_second REAL NOT NULL DEFAULT 0,
    timing_risk TEXT NOT NULL DEFAULT '',  -- LOW|HIGH|REVIEW|UNMEASURABLE|PENDING_AUDIO|''
    suggested_shorter_hungarian TEXT NOT NULL DEFAULT '',
    suggested_syllables_per_second REAL NOT NULL DEFAULT 0,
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

-- TAKE_LINEAGE_BEGIN
-- Typed take lineage (T6.57). Additive and idempotent so an existing
-- state/tf2hu.db gains these tables without rebuilding production history;
-- run/take_trace.py executes exactly this section on every connection.
-- Every measured column is nullable: a historical value that was never
-- measured stays NULL/unknown and is never inferred. Rows carry identities,
-- hashes and byte counts only - never audio bytes, model weights or logs.
CREATE TABLE IF NOT EXISTS lineage_batch (
    batch_id TEXT PRIMARY KEY NOT NULL,
    take_id TEXT NOT NULL REFERENCES take(take_id) ON DELETE RESTRICT,
    parent_batch_id TEXT REFERENCES lineage_batch(batch_id) ON DELETE RESTRICT,
    part INTEGER NOT NULL DEFAULT 1 CHECK (part >= 1),
    part_count INTEGER NOT NULL DEFAULT 1 CHECK (part_count >= 1),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'failed', 'blocked', 'skipped', 'unknown')),
    request_sha256 TEXT,
    detail_json TEXT CHECK (detail_json IS NULL OR json_valid(detail_json)),
    CHECK (part <= part_count),
    CHECK (parent_batch_id IS NULL OR parent_batch_id <> batch_id),
    CHECK (status <> 'unknown' OR request_sha256 IS NULL)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS lineage_batch_take_idx ON lineage_batch(take_id, batch_id);
CREATE INDEX IF NOT EXISTS lineage_batch_parent_idx ON lineage_batch(parent_batch_id);

CREATE TABLE IF NOT EXISTS lineage_stage (
    stage_id TEXT PRIMARY KEY NOT NULL,
    take_id TEXT NOT NULL REFERENCES take(take_id) ON DELETE RESTRICT,
    stage TEXT NOT NULL,
    component TEXT NOT NULL,
    component_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'failed', 'blocked', 'skipped', 'unknown')),
    options_json TEXT CHECK (options_json IS NULL OR json_valid(options_json)),
    seed INTEGER,
    input_sha256 TEXT,
    input_bytes INTEGER CHECK (input_bytes IS NULL OR input_bytes >= 0),
    output_sha256 TEXT,
    output_bytes INTEGER CHECK (output_bytes IS NULL OR output_bytes >= 0),
    artifact TEXT,
    request_sha256 TEXT,
    detail_json TEXT CHECK (detail_json IS NULL OR json_valid(detail_json)),
    CHECK (output_bytes IS NULL OR output_sha256 IS NOT NULL),
    CHECK (status <> 'complete' OR (input_sha256 IS NOT NULL AND output_sha256 IS NOT NULL
           AND output_bytes IS NOT NULL AND artifact IS NOT NULL)),
    CHECK (status <> 'unknown' OR (options_json IS NULL AND seed IS NULL
           AND output_sha256 IS NULL AND output_bytes IS NULL AND artifact IS NULL)),
    CHECK (status <> 'skipped' OR (output_sha256 IS NULL AND output_bytes IS NULL)),
    UNIQUE (take_id, stage)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS lineage_stage_take_idx ON lineage_stage(take_id, stage);

CREATE TABLE IF NOT EXISTS lineage_attempt (
    attempt_id TEXT PRIMARY KEY NOT NULL,
    batch_id TEXT NOT NULL REFERENCES lineage_batch(batch_id) ON DELETE RESTRICT,
    attempt INTEGER NOT NULL CHECK (attempt >= 0),
    component TEXT NOT NULL,
    component_version TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'failed', 'blocked', 'skipped', 'unknown')),
    outcome TEXT NOT NULL,
    seed INTEGER,
    part INTEGER NOT NULL CHECK (part >= 1),
    part_count INTEGER NOT NULL CHECK (part_count >= 1),
    request_task TEXT,
    request_text TEXT,
    request_options_json TEXT CHECK (request_options_json IS NULL OR json_valid(request_options_json)),
    request_identity_sha256 TEXT,
    request_serialized_sha256 TEXT,
    options_json TEXT CHECK (options_json IS NULL OR json_valid(options_json)),
    output_sha256 TEXT,
    output_bytes INTEGER CHECK (output_bytes IS NULL OR output_bytes >= 0),
    artifact TEXT,
    selected INTEGER NOT NULL DEFAULT 0 CHECK (selected IN (0, 1)),
    failure TEXT,
    detail_json TEXT CHECK (detail_json IS NULL OR json_valid(detail_json)),
    CHECK (part <= part_count),
    CHECK (output_bytes IS NULL OR output_sha256 IS NOT NULL),
    CHECK (status <> 'complete' OR (output_sha256 IS NOT NULL AND output_bytes IS NOT NULL
           AND artifact IS NOT NULL AND request_identity_sha256 IS NOT NULL)),
    CHECK (status <> 'unknown' OR (output_sha256 IS NULL AND output_bytes IS NULL)),
    CHECK (selected = 0 OR status = 'complete'),
    CHECK (status <> 'failed' OR failure IS NOT NULL),
    UNIQUE (batch_id, attempt, part)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS lineage_attempt_batch_idx ON lineage_attempt(batch_id, attempt, part);

CREATE TABLE IF NOT EXISTS lineage_attempt_reference (
    attempt_id TEXT NOT NULL REFERENCES lineage_attempt(attempt_id) ON DELETE RESTRICT,
    position INTEGER NOT NULL CHECK (position >= 0),
    text_sha256 TEXT NOT NULL,
    audio_sha256 TEXT NOT NULL,
    audio_bytes INTEGER NOT NULL CHECK (audio_bytes >= 0),
    PRIMARY KEY (attempt_id, position)
) WITHOUT ROWID;
