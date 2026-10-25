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
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = Path('/prod/audiomodels/tf2hu')
HEARTBEAT_SECONDS = 30
DEFAULT_COMMAND = 'SET_RVC_COMMAND {speaker} {dataset} {output}'
EPOCH = re.compile(r'\bepoch\s*[:=#]?\s*(\d+)\s*/\s*(\d+)\b', re.I)
LOSS_G = re.compile(r'\bloss[_\s-]*g\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)', re.I)
LOSS_D = re.compile(r'\bloss[_\s-]*d\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)', re.I)
STAGE = re.compile(r'\bstage\s*[:=]\s*(preprocess|feature|train|index)\b', re.I)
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


def emit(log_path, session, speaker, event, stage, start, epoch=0,
         total=0, loss_g='-', loss_d='-', eta='-', detail='', level='INFO'):
    """Append an entire contract line in one O_APPEND write (never truncate)."""
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    elapsed = int(time.monotonic() - start)
    detail = re.sub(r'\s+', ' ', detail).strip()[:100] or '-'
    line = (f'[{now}] [{session}] [RVC] [{level}] event={event} '
            f'speaker={speaker} stage={stage} epoch={epoch} total_epochs={total} '
            f'loss_g={loss_g} loss_d={loss_d} elapsed_s={elapsed} '
            f'eta_s={eta} detail={detail}\n').encode()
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
                log_path, session):
    start = time.monotonic()
    epoch = total = 0
    loss_g = loss_d = eta = '-'
    stage = 'preprocess'

    def update(event, detail='', level='INFO'):
        emit(log_path, session, speaker, event, stage, start, epoch, total,
             loss_g, loss_d, eta, detail, level)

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

    def consume(raw):
        nonlocal epoch, total, loss_g, loss_d, eta, stage, last
        line = raw.decode('utf-8', errors='replace').strip()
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
    if code == 0:
        if not weight.is_file() or weight.is_symlink():
            code = 1
            detail = 'exit_code=1 missing_exported_weight'
        else:
            record = {'dataset_hash': dataset_digest, 'command': command,
                      'model_hash': file_hash(weight),
                      'timestamp': datetime.now(timezone.utc).isoformat(timespec='seconds')}
            # Completed marker is written only after the exported weight was hashed.
            (output / 'provenance.txt').write_text(json.dumps(record, sort_keys=True) + '\n')
            detail = 'exit_code=0'
    else:
        detail = f'exit_code={code}'
    stage = 'done' if code == 0 else 'failed'
    update('finish', detail, 'INFO' if code == 0 else 'ERROR')
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('speakers', nargs='+', help='speaker slugs, trained sequentially')
    parser.add_argument('--dataset-root', type=Path, required=True,
                        help='each speaker has a subdirectory with training data')
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT)
    parser.add_argument('--log-path', type=Path, default=ROOT / 'log.txt')
    parser.add_argument('--session', default=os.environ.get('TF2HU_SESSION', f'rvc-{os.getpid()}'))
    parser.add_argument('--command', default=DEFAULT_COMMAND,
                        help='shlex template: {speaker} {dataset} {output}; default placeholder refuses execution')
    parser.add_argument('--weights', default='model.pth',
                        help='exported weights path relative to speaker output')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    if 'SET_RVC_COMMAND' in args.command:
        parser.error('replace SET_RVC_COMMAND with the verified RVC command before training')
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
        code = run_speaker(speaker, dataset, output, command, weight, digest,
                           args.log_path, args.session)
        if code:
            return code if code > 0 else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
