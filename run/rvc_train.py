"""Sequential external RVC trainer. No weights are ever staged in the repository.

The default command is intentionally inert: replace SET_RVC_COMMAND with the
validated RVC CLI invocation and use {speaker}, {dataset}, {output} as argv tokens
(tokens may include placeholders). Supply --weights for the exported weight path
relative to {output}; the default is model.pth. Child stdout and stderr are merged.

Recognized progress: ``epoch: N/M loss_g: X loss_d: Y`` and generic
``epoch N/M`` (case-insensitive; losses can use colon or equals, and may be
printed elsewhere on the same line). Stage changes use ``stage: preprocess``,
``stage=feature``, ``stage: train`` or ``stage=index``. Unrecognized output is
not interpreted as progress. A silent child produces heartbeats, never epochs.

VRAM accounting is per training process tree, not per device: a sampler sums
``nvidia-smi --query-compute-apps`` rows whose PID belongs to the child, so an
unrelated desktop or another job on the same card never inflates the number.
``vram_mib`` on each line is the latest attributed value; the finish line and the
provenance record carry the peak. ``--min-vram-mib`` turns a peak below the
requested floor into an explicit WARN line instead of a silent claim.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import threading
import time


ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = Path('/prod/audiomodels/tf2hu')
HEARTBEAT_SECONDS = 30
VRAM_QUERY = ('nvidia-smi --query-compute-apps=pid,used_memory '
              '--format=csv,noheader,nounits')
VRAM_INTERVAL = 2.0
DEFAULT_COMMAND = 'SET_RVC_COMMAND {speaker} {dataset} {output}'
EPOCH = re.compile(r'\bepoch\s*[:=#]?\s*(\d+)\s*/\s*(\d+)\b', re.I)
LOSS_G = re.compile(r'\bloss[_\s-]*g\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)', re.I)
LOSS_D = re.compile(r'\bloss[_\s-]*d\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)', re.I)
STAGE = re.compile(r'\bstage\s*[:=]\s*(preprocess|feature|train|index)\b', re.I)
EXCEPTION = re.compile(r'^[A-Za-z_][\w.]*(?:Error|Exception)\s*:')
SLUG = re.compile(r'^[a-z0-9][a-z0-9_-]*$')
SESSION = re.compile(r'^[A-Za-z0-9_-]+$')


def dataset_hash(directory):
    """Hash relative paths, lengths and bytes in sorted order; reject symlinks."""
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError(f'dataset directory missing or symlinked: {directory}')
    digest = hashlib.sha256()
    files = sorted(p for p in directory.rglob('*') if p.is_file() or p.is_symlink())
    if not files:
        raise ValueError(f'empty dataset: {directory}')
    for path in files:
        if path.is_symlink():
            raise ValueError(f'symlink in dataset: {path}')
        name = path.relative_to(directory).as_posix().encode()
        digest.update(len(name).to_bytes(8, 'big') + name)
        digest.update(path.stat().st_size.to_bytes(8, 'big'))
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
    return digest.hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def process_tree(root_pid):
    """Return root_pid plus every live descendant, using /proc parent links."""
    pids = {root_pid}
    parents = {}
    try:
        entries = [p for p in Path('/proc').iterdir() if p.name.isdigit()]
    except OSError:
        return pids
    for entry in entries:
        try:
            stat = (entry / 'stat').read_text()
        except OSError:
            continue
        # Fields after the parenthesised comm: state ppid ...
        tail = stat[stat.rfind(')') + 2:].split()
        if len(tail) > 1 and tail[1].isdigit():
            parents[int(entry.name)] = int(tail[1])
    grew = True
    while grew:
        grew = False
        for pid, ppid in parents.items():
            if ppid in pids and pid not in pids:
                pids.add(pid)
                grew = True
    return pids


class VramSampler:
    """Attribute GPU memory (MiB) to the training process tree, in a daemon thread.

    Sampling is best effort: a missing or failing nvidia-smi leaves the value
    unknown and never fails the training run.
    """

    def __init__(self, query, interval, pids):
        self.query = query
        self.interval = max(0.1, interval)
        self.pids = pids
        self.current = None
        self.peak = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def _sample(self):
        try:
            result = subprocess.run(self.query, capture_output=True, text=True,
                                    timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        wanted = self.pids()
        total = 0
        seen = False
        for line in result.stdout.splitlines():
            fields = [field.strip() for field in line.split(',')]
            if len(fields) < 2 or not fields[0].isdigit():
                continue
            try:
                used = int(float(fields[1].replace('MiB', '').strip()))
            except ValueError:
                continue
            if int(fields[0]) in wanted:
                total += used
                seen = True
        return total if seen else None

    def _loop(self):
        while not self._stop.is_set():
            value = self._sample()
            if value is not None:
                with self._lock:
                    self.current = value
                    self.peak = value if self.peak is None else max(self.peak, value)
            self._stop.wait(self.interval)

    def start(self):
        if not self.query:
            return
        self._thread = threading.Thread(target=self._loop, name='vram', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        return self.peak


def emit(log_path, session, speaker, event, stage, start, epoch=0,
         total=0, loss_g='-', loss_d='-', eta='-', vram='-', detail='',
         level='INFO'):
    """Append an entire contract line in one O_APPEND write (never truncate)."""
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    elapsed = int(time.monotonic() - start)
    detail = re.sub(r"\s+", " ", detail).strip()[:240] or "-"
    line = (f'[{now}] [{session}] [RVC] [{level}] event={event} '
            f'speaker={speaker} stage={stage} epoch={epoch} total_epochs={total} '
            f'loss_g={loss_g} loss_d={loss_d} elapsed_s={elapsed} '
            f'eta_s={eta} vram_mib={vram} detail={detail}\n').encode()
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        if os.write(fd, line) != len(line):
            raise OSError('incomplete log append')
    finally:
        os.close(fd)


def completed(output, weight, dataset_digest):
    try:
        record = json.loads((output / 'provenance.txt').read_text())
        return (record['dataset_hash'] == dataset_digest and
                record['model_hash'] == file_hash(weight))
    except (OSError, ValueError, KeyError):
        return False


def run_speaker(speaker, dataset, output, command, weight, dataset_digest,
                log_path, session, vram_query=VRAM_QUERY,
                vram_interval=VRAM_INTERVAL, min_vram_mib=0):
    start = time.monotonic()
    epoch = total = 0
    loss_g = loss_d = eta = '-'
    stage = 'preprocess'
    sampler = None

    def update(event, detail='', level='INFO'):
        emit(log_path, session, speaker, event, stage, start, epoch, total,
             loss_g, loss_d, eta,
             sampler.current if sampler and sampler.current is not None else '-',
             detail, level)

    output.mkdir(parents=True, exist_ok=True)
    update('start', 'launching child')
    try:
        child = subprocess.Popen(command, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, bufsize=0)
    except OSError as exc:
        stage = 'failed'
        update('finish', f'exit_code=127 spawn_error={exc}', 'ERROR')
        return 127
    selector = selectors.DefaultSelector()
    selector.register(child.stdout, selectors.EVENT_READ)
    pending = bytearray()
    last = time.monotonic()
    last_output = ''
    error_output = ''
    if vram_query:
        sampler = VramSampler(shlex.split(vram_query), vram_interval,
                              lambda: process_tree(child.pid))
        sampler.start()

    def consume(raw):
        nonlocal epoch, total, loss_g, loss_d, eta, stage, last, last_output, error_output
        line = raw.decode('utf-8', errors='replace').strip()
        if line:
            last_output = line
            if EXCEPTION.match(line):
                error_output = line
        stage_match = STAGE.search(line)
        progress = EPOCH.search(line)
        if stage_match:
            stage = stage_match.group(1).lower()
        if progress:
            stage = 'train'
            epoch, total = map(int, progress.groups())
            match_g, match_d = LOSS_G.search(line), LOSS_D.search(line)
            if match_g:
                loss_g = match_g.group(1)
            if match_d:
                loss_d = match_d.group(1)
            elapsed = time.monotonic() - start
            eta = str(int(max(0, (total - epoch) * elapsed / epoch))) if epoch else '-'
        if stage_match or progress:
            last = time.monotonic()
            update('progress' if progress else 'stage', line)

    try:
        while selector.get_map():
            timeout = max(0, HEARTBEAT_SECONDS - (time.monotonic() - last))
            ready = selector.select(timeout)
            if not ready:
                update('heartbeat', 'waiting for child output')
                last = time.monotonic()
                continue
            chunk = os.read(child.stdout.fileno(), 4096)
            if not chunk:
                selector.unregister(child.stdout)
                if pending:
                    consume(pending)
                break
            pending.extend(chunk)
            while b'\n' in pending:
                raw, _, rest = pending.partition(b'\n')
                pending = bytearray(rest)
                consume(raw)
        code = child.wait()
    except BaseException:
        child.terminate()
        child.wait()
        raise
    finally:
        selector.close()
        child.stdout.close()
        peak = sampler.stop() if sampler else None
    if code == 0:
        if not weight.is_file() or weight.is_symlink():
            code = 1
            detail = 'exit_code=1 missing_exported_weight'
        else:
            record = {'dataset_hash': dataset_digest, 'command': command,
                      'model_hash': file_hash(weight),
                      'timestamp': datetime.now(timezone.utc).isoformat(timespec='seconds')}
            if peak is not None:
                record['peak_vram_mib'] = peak
            # Completed marker is written only after the exported weight was hashed.
            (output / 'provenance.txt').write_text(json.dumps(record, sort_keys=True) + '\n')
            detail = 'exit_code=0'
    else:
        detail = f'exit_code={code}'
        # A wrapper prints its own exit message after the child's traceback, so
        # the last line is often the least informative one; the exception line is
        # the diagnosis (for example a GPU out-of-memory error).
        diagnosis = error_output or last_output
        if diagnosis:
            detail += ' last=' + re.sub(r'\s+', ' ', diagnosis)[:160]
    stage = 'done' if code == 0 else 'failed'
    update('finish', f'{detail} peak_vram_mib={peak if peak is not None else "-"}',
           'INFO' if code == 0 else 'ERROR')
    if min_vram_mib and peak is not None and peak < min_vram_mib:
        update('vram_shortfall',
               f'peak_vram_mib={peak} min_vram_mib={min_vram_mib}', 'WARN')
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('speakers', nargs='+', help='speaker slugs to train')
    parser.add_argument('--dataset-root', type=Path, required=True,
                        help='each speaker has a subdirectory with training data')
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT)
    parser.add_argument('--log-path', type=Path, default=ROOT / 'log.txt')
    parser.add_argument('--session', default=os.environ.get('TF2HU_SESSION', f'rvc-{os.getpid()}'))
    parser.add_argument('--command', default=DEFAULT_COMMAND,
                        help='shlex template: {speaker} {dataset} {output}; default placeholder refuses execution')
    parser.add_argument('--weights', default='model.pth',
                        help='exported weights path relative to speaker output')
    parser.add_argument('--vram-query', default=VRAM_QUERY,
                        help='shlex command printing "pid, used_mib" per line; empty disables sampling')
    parser.add_argument('--vram-interval', type=float, default=VRAM_INTERVAL,
                        help='seconds between VRAM samples (default 2.0)')
    parser.add_argument('--min-vram-mib', type=int, default=0,
                        help='warn when the attributed peak stays below this floor')
    parser.add_argument('--workers', type=int, default=1,
                        help='train up to N speakers at once (default 1, sequential)')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    if 'SET_RVC_COMMAND' in args.command:
        parser.error('replace SET_RVC_COMMAND with the verified RVC command before training')
    if not 1 <= args.workers <= 8:
        parser.error('--workers must be between 1 and 8')
    if not SESSION.fullmatch(args.session):
        parser.error('session must contain only letters, digits, underscores and hyphens')
    if any(not SLUG.fullmatch(s) for s in args.speakers):
        parser.error('speaker must be a lowercase slug')
    if (Path(args.weights).is_absolute() or '..' in Path(args.weights).parts
            or args.weights in ('', '.')):
        parser.error('--weights must be a relative path inside the speaker output')
    model_root = args.model_root.resolve()
    if (model_root != MODEL_ROOT and
            not (model_root.is_relative_to(ROOT / 'thirdparty' / 'tmp')
                 and args.log_path.resolve().is_relative_to(ROOT / 'thirdparty' / 'tmp'))):
        parser.error('model root must be /prod/audiomodels/tf2hu (or isolated thirdparty/tmp tests)')
    if any('{' + field + '}' not in args.command for field in ('speaker', 'dataset', 'output')):
        parser.error('command must use {speaker}, {dataset}, and {output}')
    jobs = []
    for speaker in args.speakers:
        dataset = args.dataset_root / speaker
        try:
            digest = dataset_hash(dataset)
        except ValueError as exc:
            parser.error(str(exc))
        output = args.model_root / speaker
        weight = output / args.weights
        if not args.force and completed(output, weight, digest):
            if args.dry_run:
                print(f'{speaker}: SKIP dataset hash matches')
            else:
                emit(args.log_path, args.session, speaker, 'skip', 'done',
                     time.monotonic(), detail='matching dataset hash and model weight')
            continue
        try:
            command = [part.format(speaker=speaker, dataset=str(dataset), output=str(output))
                       for part in shlex.split(args.command)]
        except (KeyError, ValueError) as exc:
            parser.error(f'invalid command template: {exc}')
        if not command:
            parser.error('empty command template')
        if args.dry_run:
            print(f'{speaker}: RUN {shlex.join(command)} dataset_hash={digest}')
            continue
        jobs.append((speaker, dataset, output, command, weight, digest))

    def train(job):
        return run_speaker(*job, args.log_path, args.session, args.vram_query,
                           args.vram_interval, args.min_vram_mib)

    if args.workers > 1 and len(jobs) > 1:
        # Each speaker is an independent process tree with its own output directory
        # and its own VRAM attribution; the log stays safe because every line is a
        # single O_APPEND write.
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            codes = list(pool.map(train, jobs))
    else:
        codes = [train(job) for job in jobs]
    for code in codes:
        if code:
            return code if code > 0 else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
