"""One RVC training step for one speaker: preprocess, train, index, export.

This is the command ``run/rvc_train.py`` is given as its ``--command`` template
(``{speaker} {dataset} {output}`` are substituted). It mirrors the argument
shapes of the pinned RVC WebUI (``train/preprocess.py``, ``train/train.py``,
``train/train_index.py``) instead of guessing them, and it turns RVC's own
progress output into the line contract the runner parses::

    stage: preprocess | feature | train | index
    epoch: N/M loss_g=X loss_d=Y

The exported weight is copied to ``<output>/model.pth`` and the retrieval index
to ``<output>/index.faiss``; nothing is written inside the repository except the
RVC experiment directory under ``thirdparty/rvc/logs``.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
RVC = ROOT / 'thirdparty' / 'rvc'
PYTHON = ROOT / 'thirdparty' / 'rvc_env' / 'bin' / 'python'
RATES = {'32k': 32000, '40k': 40000, '48k': 48000}

EPOCH_MARK = re.compile(r'(?:轮次|Train Epoch|Epoch)\s*[：:]\s*(\d+)')
LOSSES = re.compile(r'loss_disc=([-+0-9.eE]+).*?loss_gen=([-+0-9.eE]+)')
CHECKPOINT = re.compile(r'([GD])_(\d+)\.pth\Z')


def validate_checkpoint_record(record, expected_state, label):
    """Validate the exact schema consumed by RVC's permissive resume loader."""
    if not isinstance(record, dict):
        raise ValueError(f'{label} checkpoint is not a mapping')
    required = {'model', 'iteration', 'optimizer', 'learning_rate'}
    if not required <= record.keys():
        raise ValueError(f'{label} checkpoint missing fields: {sorted(required - record.keys())}')
    iteration = record['iteration']
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
        raise ValueError(f'{label} checkpoint has invalid iteration')
    learning_rate = record['learning_rate']
    if (isinstance(learning_rate, bool) or not isinstance(learning_rate, (int, float))
            or not math.isfinite(learning_rate) or learning_rate <= 0):
        raise ValueError(f'{label} checkpoint has invalid learning_rate')
    optimizer = record['optimizer']
    if (not isinstance(optimizer, dict) or not isinstance(optimizer.get('state'), dict)
            or not isinstance(optimizer.get('param_groups'), list)):
        raise ValueError(f'{label} checkpoint has invalid optimizer state')
    state = record['model']
    if not isinstance(state, dict) or state.keys() != expected_state.keys():
        raise ValueError(f'{label} checkpoint model keys differ from current architecture')
    for key, expected_shape in expected_state.items():
        value = state[key]
        shape = getattr(value, 'shape', None)
        if shape is None or tuple(shape) != tuple(expected_shape):
            raise ValueError(f'{label} checkpoint tensor shape mismatch: {key}')
    return iteration


def validate_checkpoint_pair_records(generator, discriminator,
                                     expected_generator, expected_discriminator):
    g_iteration = validate_checkpoint_record(generator, expected_generator, 'generator')
    d_iteration = validate_checkpoint_record(discriminator, expected_discriminator,
                                            'discriminator')
    if g_iteration != d_iteration:
        raise ValueError('generator/discriminator checkpoint iteration mismatch')
    return g_iteration


CHECKPOINT_VALIDATOR = r'''import os, sys, torch
from run.rvc_step import validate_checkpoint_pair_records
g_path, d_path, experiment, rate, version, f0, batch, epochs, save_every = sys.argv[1:]
sys.argv = ['train.py', '-se', save_every, '-te', epochs, '-pg', '', '-pd', '',
            '-g', '', '-bs', batch, '-e', experiment, '-sr', rate, '-sw', '1',
            '-v', version, '-f0', f0, '-l', '1', '-c', '0']
import train.train as trainer
os.environ['CUDA_VISIBLE_DEVICES'] = ''
hps = trainer.hps
if torch.cuda.is_available():
    raise RuntimeError('checkpoint validation subprocess unexpectedly sees CUDA')
if hps.if_f0 == 1:
    generator = trainer.RVC_Model_f0(
        hps.data.filter_length // 2 + 1,
        hps.train.segment_size // hps.data.hop_length,
        **hps.model, is_half=False, sr=hps.sample_rate)
else:
    generator = trainer.RVC_Model_nof0(
        hps.data.filter_length // 2 + 1,
        hps.train.segment_size // hps.data.hop_length,
        **hps.model, is_half=False)
discriminator = trainer.MultiPeriodDiscriminator(hps.model.use_spectral_norm)
def load(path):
    try:
        return torch.load(path, map_location='cpu', weights_only=True)
    except TypeError:
        return torch.load(path, map_location='cpu')
g, d = load(g_path), load(d_path)
g_schema = {key: tuple(value.shape) for key, value in generator.state_dict().items()}
d_schema = {key: tuple(value.shape) for key, value in discriminator.state_dict().items()}
validate_checkpoint_pair_records(g, d, g_schema, d_schema)
generator.load_state_dict(g['model'], strict=True)
discriminator.load_state_dict(d['model'], strict=True)
optim_g = torch.optim.AdamW(generator.parameters(), hps.train.learning_rate,
                            betas=hps.train.betas, eps=hps.train.eps)
optim_d = torch.optim.AdamW(discriminator.parameters(), hps.train.learning_rate,
                            betas=hps.train.betas, eps=hps.train.eps)
optim_g.load_state_dict(g['optimizer'])
optim_d.load_state_dict(d['optimizer'])
'''


def resolve_pretrained(rvc, rate, f0, version, *, pretrain_g=None, pretrain_d=None):
    """Locate the RVC v2 pretrained generator/discriminator for this rate.

    Training from random initialisation is not a supported quality path: it was
    measured to learn timbre and envelope but not phoneme content (the models
    reproduced neither held-out nor their own training clips). Fine-tuning the
    published v2 weights is what makes RVC usable, so a missing pair is an
    explicit refusal rather than a silent downgrade.
    """
    if pretrain_g is not None or pretrain_d is not None:
        pair = [Path(pretrain_g) if pretrain_g is not None else None,
                Path(pretrain_d) if pretrain_d is not None else None]
        if any(item is None or not item.is_file() for item in pair):
            raise SystemExit(
                'explicit pretrained paths must both exist: '
                + ', '.join(str(item) for item in pair))
        return pair[0], pair[1], []
    if version != 'v2' or f0 != 1:
        return None, None, [
            f'no pretrained pair for version={version} f0={f0}; '
            'training from random initialisation is not a quality path']
    folder = Path(rvc) / 'assets' / 'pretrained_v2'
    generator, discriminator = folder / f'f0G{rate}.pth', folder / f'f0D{rate}.pth'
    if generator.is_file() and discriminator.is_file():
        return generator.resolve(), discriminator.resolve(), []
    return None, None, [
        f'pretrained RVC v2 weights missing ({folder}/f0G{rate}.pth, '
        f'f0D{rate}.pth); training from random initialisation produces plausible '
        'babble and was the root cause of the unusable models']


def training_command(*, python, exp, rate, f0, batch, gpus, epochs, save_every,
                     cache_gpu, version, rvc=RVC, pretrain_g=None, pretrain_d=None,
                     allow_scratch=False):
    """Build the RVC trainer argv, including pretrained weights when available."""
    generator, discriminator, warnings = resolve_pretrained(
        rvc, rate, f0, version, pretrain_g=pretrain_g, pretrain_d=pretrain_d)
    if (generator is None or discriminator is None) and not allow_scratch:
        raise SystemExit(
            'refusing to train from random initialisation: ' + warnings[0]
            + '. Install the pretrained pair or pass --allow-scratch.')
    command = [str(python), '-m', 'train.train', '-e', exp, '-sr', rate,
               '-f0', str(f0), '-bs', str(batch), '-g', gpus,
               '-te', str(epochs), '-se', str(save_every), '-l', '1',
               '-c', str(cache_gpu), '-sw', '1', '-v', version]
    if generator is not None:
        command += ['-pg', str(generator)]
    if discriminator is not None:
        command += ['-pd', str(discriminator)]
    return command, warnings


def child_env(rvc):
    env = os.environ.copy()
    env.update(
        TMPDIR=str(ROOT / 'thirdparty' / 'tmp'),
        HF_HOME=str(ROOT / 'thirdparty' / 'hf-cache'),
        PYTHONPATH=str(rvc) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else ''),
        PYTHONDONTWRITEBYTECODE='1',
        PYTHONUNBUFFERED='1',
    )
    env.pop('CUDA_VISIBLE_DEVICES', None)
    return env


def stream(command, cwd, on_line=None):
    """Run a child with merged stderr, echo it, and offer each line to a parser."""
    print(f'[rvc_step] $ {subprocess.list2cmdline(command)}', flush=True)
    child = subprocess.Popen(command, cwd=str(cwd), env=child_env(cwd),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             bufsize=1, text=True, errors='replace')
    try:
        for line in child.stdout:
            line = line.rstrip('\n')
            print(line, flush=True)
            if on_line:
                on_line(line)
        return child.wait()
    except BaseException:
        child.terminate()
        child.wait()
        raise
    finally:
        child.stdout.close()


def prepare_experiment(rvc, exp_dir, rate, version):
    """Create the experiment config, as the WebUI does, and log every step.

    RVC's default ``log_interval`` of 200 means a small corpus never prints a
    loss line at all; one line per step is what makes loss visible per epoch.
    """
    exp_dir.mkdir(parents=True, exist_ok=True)
    config_path = exp_dir / 'config.json'
    template = rvc / 'configs' / version / f'{rate}.json'
    if not template.is_file():
        raise SystemExit(f'no RVC config template for {version}/{rate}: {template}')
    if config_path.exists():
        data = json.loads(config_path.read_text(encoding='utf-8'))
    else:
        data = json.loads(template.read_text(encoding='utf-8'))
    data.pop('speaker_info', None)
    if data.setdefault('train', {}).get('log_interval') != 1:
        data['train']['log_interval'] = 1
        config_path.write_text(json.dumps(data, ensure_ascii=False, indent=4,
                                          sort_keys=True) + '\n', encoding='utf-8')


def experiment_config_hash(rvc, exp_dir, rate, version):
    """Fingerprint the effective config without modifying an existing experiment."""
    config = Path(exp_dir) / 'config.json'
    template = Path(rvc) / 'configs' / version / f'{rate}.json'
    source = config if config.is_file() else template
    if not source.is_file():
        raise SystemExit(f'no RVC config template for {version}/{rate}: {template}')
    data = json.loads(source.read_text(encoding='utf-8'))
    data.pop('speaker_info', None)
    data.setdefault('train', {})['log_interval'] = 1
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def prepare_training_attempt(exp_dir, *, identity, dataset_hash, parameters,
                             config_hash, export_path=None):
    """Establish or verify the identity/config of one resumable RVC experiment.

    Existing unmarked experiment files are historical/ambiguous and are never
    adopted. A marked retry requires matching metadata and a complete, epoch-
    aligned G/D checkpoint pair whenever any checkpoints exist.
    """
    exp_dir = Path(exp_dir)
    marker_path = exp_dir / 'attempt.json'
    expected = {'identity': identity, 'dataset_hash': dataset_hash,
                'parameters': parameters, 'config_hash': config_hash}
    if marker_path.is_file():
        try:
            marker = json.loads(marker_path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ValueError(f'invalid attempt marker: {marker_path}') from error
        if any(marker.get(key) != value for key, value in expected.items()):
            raise ValueError(f'attempt identity/config mismatch: {exp_dir}')
        if 'status' in marker and marker['status'] not in ('in_progress', 'complete'):
            raise ValueError(f'ambiguous attempt status: {exp_dir}')
        checkpoints = {'G': set(), 'D': set()}
        for kind in ('G', 'D'):
            for path in exp_dir.glob(f'{kind}_*.pth'):
                match = CHECKPOINT.fullmatch(path.name)
                if not match:
                    raise ValueError(f'ambiguous checkpoint name: {path.name}')
                checkpoints[kind].add(int(match.group(2)))
        if checkpoints['G'] or checkpoints['D']:
            if not checkpoints['G'] or checkpoints['G'] != checkpoints['D']:
                raise ValueError(f'incomplete G/D checkpoint pair: {exp_dir}')
            for kind in ('G', 'D'):
                for epoch in checkpoints[kind]:
                    if (exp_dir / f'{kind}_{epoch}.pth').stat().st_size == 0:
                        raise ValueError(f'empty {kind}/{epoch} checkpoint: {exp_dir}')
        if marker.get('status') == 'complete':
            if export_path is None or not Path(export_path).is_file():
                raise ValueError(f'completed attempt is missing its export: {exp_dir}')
            digest = hashlib.sha256(Path(export_path).read_bytes()).hexdigest()
            if marker.get('export_hash') != digest:
                raise ValueError(f'completed attempt export hash mismatch: {exp_dir}')
            return 'complete'
        return 'resume'

    existing = list(exp_dir.iterdir()) if exp_dir.is_dir() else []
    if existing:
        raise ValueError(f'unmarked historical experiment; refusing to infer attempt: {exp_dir}')
    if export_path is not None and Path(export_path).exists():
        raise ValueError(f'unmarked historical export; refusing to overwrite: {export_path}')
    exp_dir.mkdir(parents=True, exist_ok=True)
    partial = marker_path.with_name(marker_path.name + '.partial')
    partial.write_text(json.dumps(expected, sort_keys=True, allow_nan=False) + '\n',
                       encoding='utf-8')
    os.replace(partial, marker_path)
    return 'fresh'


def validate_checkpoint_pair(exp_dir, *, python, rvc, experiment, rate, version,
                             f0, batch, epochs, save_every=10, runner=None):
    """CPU-load the latest matched pair against the actual configured RVC models."""
    exp_dir = Path(exp_dir)
    pairs = {}
    for kind in ('G', 'D'):
        paths = []
        for path in exp_dir.glob(f'{kind}_*.pth'):
            match = CHECKPOINT.fullmatch(path.name)
            if not match:
                raise ValueError(f'ambiguous checkpoint name: {path.name}')
            paths.append((int(match.group(2)), path))
        if not paths:
            raise ValueError(f'missing {kind} checkpoint: {exp_dir}')
        pairs[kind] = dict(paths)
    common = pairs['G'].keys() & pairs['D'].keys()
    if not common or pairs['G'].keys() != pairs['D'].keys():
        raise ValueError(f'incomplete G/D checkpoint pair: {exp_dir}')
    step = max(common)
    command = [str(python), '-c', CHECKPOINT_VALIDATOR,
               str(pairs['G'][step]), str(pairs['D'][step]), experiment,
               rate, version, str(f0), str(batch), str(epochs), str(save_every)]
    env = os.environ.copy()
    env.update(CUDA_VISIBLE_DEVICES='', PYTHONDONTWRITEBYTECODE='1',
               TMPDIR=str(ROOT / 'thirdparty' / 'tmp'),
               PYTHONPATH=str(ROOT) + os.pathsep + str(rvc)
               + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else ''))
    execute = subprocess.run if runner is None else runner
    result = execute(command, cwd=str(rvc), env=env, capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError(f'RVC checkpoint validation failed: {detail}')
    return step


def require_exported_weight(weight):
    weight = Path(weight)
    if not weight.is_file() or weight.stat().st_size == 0:
        raise SystemExit(f'training finished without exporting {weight}')
    return weight


def complete_training_attempt(exp_dir, weight):
    marker_path = Path(exp_dir) / 'attempt.json'
    marker = json.loads(marker_path.read_text(encoding='utf-8'))
    marker['status'] = 'complete'
    marker['export_hash'] = hashlib.sha256(Path(weight).read_bytes()).hexdigest()
    partial = marker_path.with_name(marker_path.name + '.partial')
    partial.write_text(json.dumps(marker, sort_keys=True, allow_nan=False) + '\n',
                       encoding='utf-8')
    os.replace(partial, marker_path)


def publish_export(exp_dir, output, weight):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    target = output / 'model.pth'
    staging = output / 'model.pth.partial'
    shutil.copyfile(weight, staging)
    os.replace(staging, target)
    indexes = sorted(Path(exp_dir).glob('*.index'), key=lambda p: p.stat().st_mtime)
    if indexes:
        index_target = output / 'index.faiss'
        index_staging = output / 'index.faiss.partial'
        shutil.copyfile(indexes[-1], index_staging)
        os.replace(index_staging, index_target)
    return target


def effective_batch(clips, requested):
    """Shrink the batch for a small corpus so the sampler stops repeating clips."""
    return min(requested, max(4, clips // 4))


def require_output(directory, what):
    """RVC preprocessing logs its own failures and still exits 0; check the output."""
    if not directory.is_dir() or not any(directory.iterdir()):
        raise SystemExit(f'{what} produced nothing in {directory}')


def write_filelist(exp_dir, version, f0=True):
    """Write RVC's training filelist, as the WebUI does (without mute padding)."""
    gt = exp_dir / '0_gt_wavs'
    feat = exp_dir / ('3_feature768' if version == 'v2' else '3_feature256')
    f0_dir = exp_dir / '2a_f0'
    f0nsf_dir = exp_dir / '2b-f0nsf'
    lines = []
    for wav in sorted(gt.glob('*.wav')):
        name = wav.stem
        npy = feat / f'{name}.npy'
        if not npy.is_file():
            continue
        if f0:
            a, b = f0_dir / f'{name}.wav.npy', f0nsf_dir / f'{name}.wav.npy'
            if not (a.is_file() and b.is_file()):
                continue
            lines.append(f'{wav}|{npy}|{a}|{b}|0')
        else:
            lines.append(f'{wav}|{npy}|0')
    if not lines:
        raise SystemExit(f'no usable feature rows in {exp_dir}')
    (exp_dir / 'filelist.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return len(lines)


def parse_line(line, state):
    """Read one RVC output line; return a new epoch number when one starts."""
    losses = LOSSES.search(line)
    if losses:
        state['d'], state['g'] = losses.group(1), losses.group(2)
    mark = EPOCH_MARK.search(line)
    if mark:
        epoch = int(mark.group(1))
        if epoch != state['epoch']:
            state['epoch'] = epoch
            return epoch
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--speaker', required=True)
    parser.add_argument('--dataset', type=Path, required=True,
                        help='staged speaker directory containing train/')
    parser.add_argument('--output', type=Path, required=True,
                        help='model directory that receives model.pth and index.faiss')
    parser.add_argument('--rvc', type=Path, default=RVC)
    parser.add_argument('--python', type=Path, default=PYTHON)
    parser.add_argument('--rate', choices=sorted(RATES), default='48k')
    parser.add_argument('--version', choices=('v1', 'v2'), default='v2')
    parser.add_argument('--batch', type=int, default=8)
    parser.add_argument('--epochs', type=int, default=20)
    parser.add_argument('--save-every', type=int, default=0,
                        help='checkpoint interval; defaults to --epochs')
    parser.add_argument('--f0', type=int, choices=(0, 1), default=1)
    parser.add_argument('--cache-gpu', type=int, choices=(0, 1), default=0)
    parser.add_argument('--gpus', default='0')
    parser.add_argument('--nproc', type=int, default=4,
                        help='preprocess worker count')
    parser.add_argument('--per', type=float, default=3.7,
                        help='slice length in seconds')
    parser.add_argument('--index-cpu', type=int, default=4)
    parser.add_argument('--reuse-features', action='store_true',
                        help='skip preprocessing when features already exist')
    parser.add_argument('--fresh', action='store_true',
                        help='drop previous checkpoints and exported weights first')
    parser.add_argument('--pretrain-g', type=Path, default=None,
                        help='override the pretrained generator checkpoint')
    parser.add_argument('--pretrain-d', type=Path, default=None,
                        help='override the pretrained discriminator checkpoint')
    parser.add_argument('--allow-scratch', action='store_true',
                        help='permit training without pretrained weights (not a quality path)')
    parser.add_argument('--exp', default='',
                        help='experiment name (default tf2hu_<speaker>)')
    parser.add_argument('--attempt-id')
    parser.add_argument('--dataset-hash')
    parser.add_argument('--attempt-parameters', type=json.loads)
    args = parser.parse_args(argv)

    rvc = args.rvc.resolve()
    if not (rvc / 'train' / 'train.py').is_file():
        raise SystemExit(f'not an RVC checkout: {rvc}')
    if not args.python.is_file():
        raise SystemExit(f'missing RVC python: {args.python}')

    train_dir = (args.dataset / 'train').resolve()
    clips = sorted(p for p in train_dir.glob('*.wav')) if train_dir.is_dir() else []
    if not clips:
        raise SystemExit(f'no training wavs in {train_dir}')

    rate = RATES[args.rate]
    # A batch larger than the corpus is padded with repeated clips, so a small
    # speaker would train on the same few lines over and over. Four clips per
    # slot keeps real sample diversity while still filling VRAM on big corpora.
    batch = effective_batch(len(clips), args.batch)
    if batch != args.batch:
        print(f'[rvc_step] batch {args.batch} -> {batch} for {len(clips)} clips', flush=True)
    exp = args.exp or f'tf2hu_{args.speaker}'
    exp_dir = rvc / 'logs' / exp
    guarded = (args.attempt_id is not None or args.dataset_hash is not None
               or args.attempt_parameters is not None)
    if guarded and (args.attempt_id is None or args.dataset_hash is None
                    or args.attempt_parameters is None):
        raise SystemExit('attempt identity, dataset hash and parameters must be supplied together')
    attempt_mode = None
    config_hash = None
    weight = rvc / 'assets' / 'weights' / f'{exp}.pth'
    if guarded:
        config_hash = experiment_config_hash(rvc, exp_dir, args.rate, args.version)
        attempt_mode = prepare_training_attempt(
            exp_dir, identity=args.attempt_id, dataset_hash=args.dataset_hash,
            parameters=args.attempt_parameters, config_hash=config_hash,
            export_path=weight)
        if args.fresh and attempt_mode == 'resume':
            raise SystemExit('refusing --fresh for an identity-bound retry')
        if args.fresh and attempt_mode == 'complete':
            raise SystemExit('refusing --fresh for a completed identity-bound attempt')
        if attempt_mode == 'complete':
            target = publish_export(exp_dir, args.output, weight)
            print(f'[rvc_step] reused completed export {target} '
                  f'({target.stat().st_size} bytes) from {len(clips)} clips', flush=True)
            return 0
        if attempt_mode == 'resume' and any(exp_dir.glob('G_*.pth')):
            validate_checkpoint_pair(
                exp_dir, python=args.python, rvc=rvc, experiment=exp,
                rate=args.rate, version=args.version, f0=args.f0, batch=batch,
                epochs=args.epochs, save_every=args.save_every or args.epochs)
    prepare_experiment(rvc, exp_dir, args.rate, args.version)
    if args.fresh:
        for stale in list(exp_dir.glob('G_*.pth')) + list(exp_dir.glob('D_*.pth')):
            stale.unlink()
        (rvc / 'assets' / 'weights' / f'{exp}.pth').unlink(missing_ok=True)

    feature_dir = exp_dir / ('3_feature768' if args.version == 'v2' else '3_feature256')
    feature_dirs = [feature_dir, exp_dir / '2a_f0', exp_dir / '2b-f0nsf'] if args.f0 else [feature_dir]
    have_features = all(d.is_dir() and any(d.iterdir()) for d in feature_dirs)
    if args.reuse_features and have_features:
        print(f'[rvc_step] reusing {feature_dir.name} with '
              f'{len(list(feature_dir.iterdir()))} files', flush=True)
    else:
        print('stage: preprocess', flush=True)
        code = stream([str(args.python), '-m', 'train.preprocess', str(train_dir),
                       str(rate), str(args.nproc), str(exp_dir), 'False',
                       f'{args.per:.1f}'], rvc)
        if code:
            raise SystemExit(f'preprocess failed with {code}')
        require_output(exp_dir / '0_gt_wavs', 'preprocess')
        if args.f0:
            print('stage: feature', flush=True)
            code = stream([str(args.python), '-m', 'train.dataset.extract_f0', 'cuda',
                           '1', '0', args.gpus.split('-')[0], str(exp_dir), 'True'], rvc)
            if code:
                raise SystemExit(f'f0 extraction failed with {code}')
            require_output(exp_dir / '2a_f0', 'f0 extraction')
            require_output(exp_dir / '2b-f0nsf', 'f0 extraction')
        print('stage: feature', flush=True)
        code = stream([str(args.python), '-m', 'train.dataset.extract_hubert_feature',
                       'cuda', '1', '0', args.gpus.split('-')[0], str(exp_dir),
                       args.version, 'True'], rvc)
        if code:
            raise SystemExit(f'HuBERT extraction failed with {code}')
        require_output(feature_dir, 'HuBERT extraction')

    rows = write_filelist(exp_dir, args.version, f0=bool(args.f0))
    print(f'[rvc_step] filelist rows={rows}', flush=True)

    (rvc / 'assets' / 'weights').mkdir(parents=True, exist_ok=True)
    total = args.epochs
    save_every = args.save_every or args.epochs
    print('stage: train', flush=True)
    state = {'epoch': 0, 'g': '-', 'd': '-'}

    def parse(line):
        epoch = parse_line(line, state)
        if epoch is not None:
            print(f'epoch: {epoch}/{total} loss_g={state["g"]} loss_d={state["d"]}',
                  flush=True)

    command, warnings = training_command(
        python=args.python, exp=exp, rate=args.rate, f0=args.f0, batch=batch,
        gpus=args.gpus, epochs=total, save_every=save_every,
        cache_gpu=args.cache_gpu, version=args.version, rvc=rvc,
        pretrain_g=args.pretrain_g, pretrain_d=args.pretrain_d,
        allow_scratch=args.allow_scratch)
    for warning in warnings:
        print(f'[rvc_step] warning: {warning}', flush=True)
    code = stream(command, cwd=rvc, on_line=parse)
    if code:
        raise SystemExit(f'training failed with {code}')

    print('stage: index', flush=True)
    code = stream([str(args.python), '-m', 'train.train_index', exp, args.version,
                   str(args.output), str(args.index_cpu), 'single'], rvc)
    if code:
        print(f'[rvc_step] index build failed with {code}; continuing without an index',
              flush=True)

    weight = require_exported_weight(weight)
    target = publish_export(exp_dir, args.output, weight)
    if guarded:
        complete_training_attempt(exp_dir, weight)
    print(f'[rvc_step] exported {target} ({target.stat().st_size} bytes) '
          f'from {len(clips)} clips', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
