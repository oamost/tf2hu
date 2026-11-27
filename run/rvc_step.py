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
RVC experiment directory under ``paths.THIRDPARTY/rvc/logs``.

The stage also records what it actually read: ``provenance.json`` next to the
experiment binds every resolved training slice to its dataset-manifest row and
carries a content-derived fingerprint of the extracted features/F0, so a later
extraction change makes the old record visibly stale instead of silently
reusable.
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

import numpy

from common import paths


ROOT = Path(__file__).resolve().parents[1]
RVC = paths.THIRDPARTY / 'rvc'
PYTHON = paths.THIRDPARTY / 'rvc_env' / 'bin' / 'python'
RATES = {'32k': 32000, '40k': 40000, '48k': 48000}
FEATURE_DIRECTORIES = {'v1': '3_feature256', 'v2': '3_feature768'}
FEATURE_WIDTHS = {'v1': 256, 'v2': 768}
F0_COARSE_DIR = '2a_f0'
F0_NSF_DIR = '2b-f0nsf'
F0_SUFFIX = '.wav.npy'
# train/train.py:183 installs these boundaries; data_utils.py:47 computes
# length = os.path.getsize(audiopath) // (3 * hop_length).
SAMPLER_BOUNDARIES = (100, 200, 300, 400, 500, 600, 700, 800, 900)
# extract_f0.py skips clips whose pitch is entirely zero, in either locale.
UNVOICED_F0_MARKERS = ('All pitch values are zero', '音高全部为0')
WAV_16K_RATE = 16000
HUBERT_HOP = 320
HUBERT_RECEPTIVE_FIELD = 400
F0_HOP = 160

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
        TMPDIR=str(paths.TMP),
        HF_HOME=str(paths.THIRDPARTY / 'hf-cache'),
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
               TMPDIR=str(paths.TMP),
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


def auto_epochs(accepted, batch, target_steps, min_epochs=40, max_epochs=500):
    """Epochs that reach about ``target_steps`` optimiser steps for this corpus.

    One epoch is ``ceil(accepted / batch)`` steps; a big corpus needs few epochs,
    a tiny one many, but the cap keeps a tiny corpus from being memorised.
    """
    if accepted < 1 or batch < 1 or target_steps < 1:
        raise ValueError('accepted slices, batch and target steps must be positive')
    steps_per_epoch = -(-accepted // batch)
    wanted = -(-target_steps // steps_per_epoch)
    return max(min_epochs, min(max_epochs, wanted))


def effective_batch(clips, requested):
    """Shrink the batch for a small corpus so the sampler stops repeating clips."""
    return min(requested, max(4, clips // 4))


def require_output(directory, what):
    """RVC preprocessing logs its own failures and still exits 0; check the output."""
    if not directory.is_dir() or not any(directory.iterdir()):
        raise SystemExit(f'{what} produced nothing in {directory}')


class TrainingProductError(ValueError):
    """Training inputs are incomplete or inconsistent; carry the evidence."""

    def __init__(self, problems, evidence=None):
        self.problems = list(problems)
        self.evidence = evidence
        shown = '; '.join(
            f"{item['code']} {item['name']}: {item['detail']}"
            for item in self.problems[:8])
        remaining = len(self.problems) - 8
        if remaining > 0:
            shown += f' (+{remaining} more)'
        super().__init__(
            f'{len(self.problems)} training product problem(s): {shown}')


def sampler_length(wav, hop_length):
    """Return RVC's sampler length for one WAV, from its actual file bytes.

    This is deliberately not a duration estimate: RVC's dataset uses
    ``os.path.getsize(audiopath) // (3 * hop_length)``, so a float32 48 kHz
    preprocessed WAV yields twice the sampler length of a PCM16 file with the
    same frame count.
    """
    if isinstance(hop_length, bool) or not isinstance(hop_length, int) or hop_length <= 0:
        raise ValueError('hop_length must be a positive integer')
    wav = Path(wav)
    if not wav.is_file():
        raise ValueError(f'missing sampler input: {wav}')
    size = wav.stat().st_size
    if size <= 0:
        raise ValueError(f'empty sampler input: {wav}')
    return size // (3 * hop_length)


def sampler_bucket(length, boundaries=SAMPLER_BOUNDARIES):
    """Classify a sampler length exactly as DistributedBucketSampler._bisect.

    Boundaries are lower-exclusive and upper-inclusive. Returns
    ``(bucket_index, None)`` for a sampled row and ``(None, reason)`` when the
    row is discarded before training.
    """
    values = tuple(boundaries)
    if len(values) < 2 or any(
            isinstance(value, bool) or not isinstance(value, int)
            for value in values) or any(
            left >= right for left, right in zip(values, values[1:])):
        raise ValueError('sampler boundaries must be increasing integers')
    if length <= values[0]:
        return None, f'length<={values[0]}'
    for index in range(len(values) - 1):
        if values[index] < length <= values[index + 1]:
            return index, None
    return None, f'length>{values[-1]}'


def _file_stems(directory, suffix):
    """Map each product stem to its path, using only regular files."""
    directory = Path(directory)
    if not directory.is_dir():
        return {}
    return {
        path.name[:-len(suffix)]: path
        for path in sorted(directory.iterdir())
        if path.is_file() and path.name.endswith(suffix)
    }


def _npy_metadata(path, *, label, ndim, width=None, kinds):
    """Read an npy header through numpy, validating shape, dtype and finiteness."""
    try:
        array = numpy.load(path, mmap_mode='r', allow_pickle=False)
    except Exception as error:  # numpy reports many different exception types
        raise ValueError(f'{label} is unreadable: {error}') from error
    try:
        if array.ndim != ndim:
            raise ValueError(f'{label} must be {ndim}-D, got shape {array.shape}')
        if width is not None and int(array.shape[1]) != width:
            raise ValueError(
                f'{label} width {int(array.shape[1])} != {width}: {array.shape}')
        rows = int(array.shape[0])
        if rows < 1:
            raise ValueError(f'{label} has no rows: {array.shape}')
        if array.dtype.kind not in kinds:
            raise ValueError(f'{label} dtype {array.dtype} is not one of {kinds}')
        for start in range(0, rows, 8192):
            chunk = numpy.asarray(array[start:start + 8192])
            if not numpy.isfinite(chunk).all():
                raise ValueError(
                    f'{label} contains NaN/Inf near row {start}: {array.shape}')
        return {
            'shape': [int(value) for value in array.shape],
            'rows': rows,
            'dtype': str(array.dtype),
        }
    finally:
        del array


_WAV_BACKEND = False


def _wav_backend():
    """Pick an installed mature WAV decoder once, preferring scipy/soundfile."""
    global _WAV_BACKEND
    if _WAV_BACKEND is not False:
        return _WAV_BACKEND
    try:
        from scipy.io import wavfile
        _WAV_BACKEND = ('scipy', wavfile)
        return _WAV_BACKEND
    except ImportError:
        pass
    try:
        import soundfile
        _WAV_BACKEND = ('soundfile', soundfile)
        return _WAV_BACKEND
    except ImportError:
        pass
    try:
        import av
        _WAV_BACKEND = ('av', av)
        return _WAV_BACKEND
    except ImportError:
        _WAV_BACKEND = None
        return None


def wav_metadata(path):
    """Decode a WAV with an installed library and report frames/rate/channels.

    Raises ``ValueError`` for unreadable, truncated, empty or non-finite audio.
    No WAV header is parsed by hand; float32 and PCM16 both go through the
    decoder.
    """
    backend = _wav_backend()
    if backend is None:
        raise ValueError('no mature WAV decoder available (scipy/soundfile/av)')
    kind, module = backend
    try:
        if kind == 'scipy':
            rate, data = module.read(str(path))
            data = numpy.asarray(data)
            if data.ndim == 1:
                channels, frames = 1, int(data.shape[0])
            elif data.ndim == 2:
                frames, channels = int(data.shape[0]), int(data.shape[1])
            else:
                raise ValueError(f'unexpected WAV array rank: {data.ndim}')
            finite = bool(numpy.isfinite(data).all())
        elif kind == 'soundfile':
            info = module.info(str(path))
            if info.format != 'WAV':
                raise ValueError(f'not a WAV container: {info.format}')
            rate, channels, frames = int(info.samplerate), int(info.channels), int(info.frames)
            finite = True
            counted = 0
            for block in module.blocks(str(path), blocksize=65536,
                                       dtype='float64', always_2d=True):
                counted += int(block.shape[0])
                if not numpy.isfinite(block).all():
                    finite = False
            if counted != frames:
                raise ValueError(f'decoded {counted} frames but header says {frames}')
        else:
            container = module.open(str(path))
            try:
                if not container.streams.audio:
                    raise ValueError('no audio stream')
                if 'wav' not in (container.format.name or '').split(','):
                    raise ValueError(
                        f'not a WAV container: {container.format.name}')
                stream = container.streams.audio[0]
                codec = stream.codec_context.name or ''
                if not codec.startswith('pcm_'):
                    raise ValueError(f'not uncompressed PCM audio: {codec}')
                rate, channels = int(stream.rate), int(stream.channels)
                frames, finite = 0, True
                for frame in container.decode(stream):
                    samples = frame.to_ndarray()
                    frames += int(samples.shape[-1])
                    if not numpy.isfinite(samples).all():
                        finite = False
            finally:
                container.close()
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(f'WAV decode failed: {error}') from error
    if frames < 1:
        raise ValueError('WAV has no audio frames')
    if not finite:
        raise ValueError('WAV contains NaN/Inf samples')
    return {
        'sample_rate': rate,
        'channels': channels,
        'frames': frames,
    }


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _read_unvoiced_lines(exp_dir, offset=0):
    """Read unvoiced-skip lines, optionally only those appended after offset."""
    log = Path(exp_dir) / 'extract_f0_feature.log'
    if not log.is_file():
        return []
    try:
        size = log.stat().st_size
        if offset < 0 or offset > size:
            return []
        with open(log, 'r', encoding='utf-8', errors='replace') as handle:
            handle.seek(offset)
            lines = handle.read().splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        if not any(marker in line for marker in UNVOICED_F0_MARKERS):
            continue
        raw = re.split(r'[:：]', line)[-1].strip()
        if raw.endswith('.wav'):
            found.append({'line': line.strip(), 'path': raw})
    return found


def _historical_unvoiced_entries(exp_dir):
    """Historical, unverified log entries keyed by the file stem in the log."""
    entries = {}
    for item in _read_unvoiced_lines(exp_dir):
        entries[Path(item['path']).stem] = item
    return entries


def snapshot_unvoiced_sources(exp_dir):
    """Fingerprint the exact 16 kHz source set immediately before extraction."""
    exp_dir = Path(exp_dir)
    source_dir = (exp_dir / '1_16k_wavs').resolve()
    files = {}
    for path in sorted(source_dir.glob('*.wav')):
        if not path.is_file() or path.is_symlink():
            continue
        resolved = path.resolve(strict=True)
        files[path.stem] = {'path': str(resolved), 'sha256': _sha256_file(resolved)}
    return {'source_dir': str(source_dir), 'files': files}


def capture_unvoiced_evidence(exp_dir, log_offset, source_snapshot):
    """Bind new extraction skips to the unchanged pre-extraction source set."""
    exp_dir = Path(exp_dir)
    source_dir = (exp_dir / '1_16k_wavs').resolve()
    if (not isinstance(source_snapshot, dict)
            or source_snapshot.get('source_dir') != str(source_dir)
            or not isinstance(source_snapshot.get('files'), dict)):
        raise ValueError('unvoiced source snapshot is required and must match experiment')
    expected_files = source_snapshot['files']
    current_files = _file_stems(source_dir, '.wav')
    membership_matches = set(current_files) == set(expected_files)
    evidence = {}
    for item in _read_unvoiced_lines(exp_dir, offset=log_offset):
        path = Path(item['path'])
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError):
            name = path.stem
            expected = expected_files.get(name)
            if expected and Path(os.path.abspath(str(path))).parent == source_dir:
                evidence[name] = {
                    'path': expected['path'], 'sha256': '',
                    'expected_sha256': expected['sha256'],
                    'observed_sha256': None, 'source_set_matches': False,
                    'reason': 'source file missing after extraction',
                    'log_offset': log_offset, 'line': item['line'],
                }
            continue
        name = resolved.stem
        if resolved.parent != source_dir or name in evidence:
            continue
        expected = expected_files.get(name)
        observed_hash = _sha256_file(resolved)
        unchanged = (expected is not None
                     and expected.get('path') == str(resolved)
                     and expected.get('sha256') == observed_hash)
        evidence[resolved.stem] = {
            'path': str(resolved),
            'sha256': observed_hash,
            'expected_sha256': expected.get('sha256') if expected else None,
            'observed_sha256': observed_hash,
            'source_set_matches': membership_matches,
            'reason': (None if unchanged and membership_matches else
                       'source set changed during F0 extraction' if not membership_matches else
                       'source bytes changed during F0 extraction'),
            'log_offset': log_offset,
            'line': item['line'],
        }
    return evidence


def _unvoiced_evidence_valid(item, expected_path):
    if not isinstance(item, dict):
        return False
    try:
        if Path(item['path']).resolve() != Path(expected_path).resolve():
            return False
        if not isinstance(item['log_offset'], int) or item['log_offset'] < 0:
            return False
        if (not item.get('sha256') or not item.get('line')
                or item.get('expected_sha256') != item.get('observed_sha256')
                or item.get('source_set_matches') is not True):
            return False
        return item['sha256'] == _sha256_file(expected_path)
    except (OSError, RuntimeError, KeyError, TypeError):
        return False


def effective_hop_length(rvc, exp_dir, rate, version):
    """Read the hop length the trainer will actually use."""
    config = Path(exp_dir) / 'config.json'
    template = Path(rvc) / 'configs' / version / f'{rate}.json'
    source = config if config.is_file() else template
    if not source.is_file():
        raise SystemExit(f'no RVC config template for {version}/{rate}: {template}')
    try:
        data = json.loads(source.read_text(encoding='utf-8'))
        hop = data['data']['hop_length']
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f'invalid RVC config {source}: {error}') from error
    if isinstance(hop, bool) or not isinstance(hop, int) or hop <= 0:
        raise SystemExit(f'invalid RVC hop_length in {source}: {hop!r}')
    return hop


def planned_filelist_rows(exp_dir, version, f0=True):
    """Build the filelist rows write_filelist would emit, without writing."""
    exp_dir = Path(exp_dir)
    gt = exp_dir / '0_gt_wavs'
    feat = exp_dir / FEATURE_DIRECTORIES[version]
    lines = []
    for wav in sorted(gt.glob('*.wav')):
        name = wav.stem
        npy = feat / f'{name}.npy'
        if not npy.is_file():
            continue
        if f0:
            a = exp_dir / F0_COARSE_DIR / f'{name}{F0_SUFFIX}'
            b = exp_dir / F0_NSF_DIR / f'{name}{F0_SUFFIX}'
            if not (a.is_file() and b.is_file()):
                continue
            lines.append(f'{wav}|{npy}|{a}|{b}|0')
        else:
            lines.append(f'{wav}|{npy}|0')
    return lines


def _listed_path(field, base):
    """Normalize a filelist path, refusing relative-without-base and symlinks."""
    candidate = Path(field)
    if not candidate.is_absolute():
        if base is None:
            raise ValueError('relative path requires an explicit path_base')
        candidate = Path(base) / candidate
    normalized = Path(os.path.abspath(str(candidate)))
    if normalized.is_symlink() or os.path.realpath(str(normalized)) != str(normalized):
        raise ValueError(f'symlinked path: {candidate}')
    return normalized


def _same_path(left, right):
    try:
        return Path(left).resolve() == Path(right).resolve()
    except (OSError, RuntimeError):
        return False


def reconcile_training_products(exp_dir, *, version, f0, hop_length, sample_rate,
                                filelist_rows=None, read_filelist=True,
                                path_base=None, unvoiced_evidence=None,
                                boundaries=SAMPLER_BOUNDARIES):
    """Reconcile slices, features/F0, filelist rows, sampler and retrieval.

    Returns in-memory evidence and raises ``TrainingProductError`` when a
    required product is missing, unreadable or inconsistent. A missing F0 pair
    is accepted only with in-memory evidence captured during the current
    extraction invocation and bound to the current source bytes. Sampler
    exclusions are reported, never removed.
    """
    exp_dir = Path(exp_dir)
    if version not in FEATURE_DIRECTORIES:
        raise ValueError(f'unsupported RVC version: {version}')
    if not isinstance(f0, bool):
        raise TypeError('f0 must be a bool')
    if isinstance(hop_length, bool) or not isinstance(hop_length, int) or hop_length <= 0:
        raise ValueError('hop_length must be a positive integer')
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate <= 0:
        raise ValueError('sample_rate must be a positive integer')
    if path_base is not None:
        path_base = Path(path_base)
        if not path_base.is_dir():
            raise ValueError(f'path_base is not an existing directory: {path_base}')
    if unvoiced_evidence is not None and not isinstance(unvoiced_evidence, dict):
        raise TypeError('unvoiced_evidence must be a mapping or None')
    # Validate the boundary table once through the shared classifier.
    sampler_bucket(0, boundaries)
    problems = []

    def problem(code, name, detail):
        problems.append({'code': code, 'name': name, 'detail': detail})

    gt = _file_stems(exp_dir / '0_gt_wavs', '.wav')
    wavs16 = _file_stems(exp_dir / '1_16k_wavs', '.wav')
    feature_dir = exp_dir / FEATURE_DIRECTORIES[version]
    features = _file_stems(feature_dir, '.npy')
    f0a = _file_stems(exp_dir / F0_COARSE_DIR, F0_SUFFIX) if f0 else {}
    f0b = _file_stems(exp_dir / F0_NSF_DIR, F0_SUFFIX) if f0 else {}
    historical_unvoiced = _historical_unvoiced_entries(exp_dir) if f0 else {}

    if not gt:
        problem('missing_gt_wavs', '0_gt_wavs', f'no preprocessed WAVs in {exp_dir}')
    if not wavs16:
        problem('missing_16k_wavs', '1_16k_wavs',
                f'no 16 kHz WAVs in {exp_dir}')

    feature_meta = {}
    for name, path in sorted(features.items()):
        try:
            feature_meta[name] = _npy_metadata(
                path, label='feature', ndim=2, width=FEATURE_WIDTHS[version],
                kinds='f')
        except ValueError as error:
            problem('invalid_feature', name, str(error))

    f0_meta = {}
    if f0:
        for name, path in sorted(f0a.items()):
            try:
                f0_meta[('coarse', name)] = _npy_metadata(
                    path, label='f0', ndim=1, kinds='iu')
            except ValueError as error:
                problem('invalid_f0', name, str(error))
        for name, path in sorted(f0b.items()):
            try:
                f0_meta[('nsf', name)] = _npy_metadata(
                    path, label='f0nsf', ndim=1, kinds='f')
            except ValueError as error:
                problem('invalid_f0', name, str(error))
        for name in sorted(set(f0a) & set(f0b)):
            coarse = f0_meta.get(('coarse', name))
            nsf = f0_meta.get(('nsf', name))
            if coarse and nsf and coarse['rows'] != nsf['rows']:
                problem('invalid_f0', name,
                        f"coarse/nsf length mismatch: {coarse['rows']} != {nsf['rows']}")

    slices = []
    exclusions = []
    expected = set()
    for name in sorted(gt):
        path = gt[name]
        entry = {
            'name': name,
            'gt_wav': str(path),
            'gt_bytes': None,
            'gt_frames': None,
            'gt_sample_rate': None,
            'gt_channels': None,
            'sampler_length': None,
            'sampler_bucket': None,
            'sampler_status': 'invalid',
            'sampler_reason': None,
            'wav_16k': name in wavs16,
            'wav16_frames': None,
            'wav16_sample_rate': None,
            'wav16_channels': None,
            'feature_npy': str(features[name]) if name in features else None,
            'feature_shape': feature_meta.get(name, {}).get('shape'),
            'feature_rows': feature_meta.get(name, {}).get('rows'),
            'f0_coarse': name in f0a,
            'f0_nsf': name in f0b,
            'f0_exclusion': None,
            'filelist': None,
        }
        gt_meta = None
        try:
            entry['gt_bytes'] = path.stat().st_size
            length = sampler_length(path, hop_length)
            entry['sampler_length'] = length
            bucket, reason = sampler_bucket(length, boundaries)
            entry['sampler_bucket'] = bucket
            entry['sampler_reason'] = reason
            entry['sampler_status'] = 'accepted' if bucket is not None else 'excluded'
        except (OSError, ValueError) as error:
            problem('invalid_gt_wav', name, str(error))
        try:
            gt_meta = wav_metadata(path)
            entry.update({
                'gt_frames': gt_meta['frames'],
                'gt_sample_rate': gt_meta['sample_rate'],
                'gt_channels': gt_meta['channels'],
            })
            if gt_meta['sample_rate'] != sample_rate:
                problem('invalid_gt_wav', name,
                        f"sample rate {gt_meta['sample_rate']} != {sample_rate}")
            if gt_meta['channels'] != 1:
                problem('invalid_gt_wav', name,
                        f"channels {gt_meta['channels']} != 1")
        except ValueError as error:
            problem('invalid_gt_wav', name, str(error))

        wav16_meta = None
        if name not in wavs16:
            problem('missing_16k_wav', name,
                    f'no 1_16k_wavs/{name}.wav for the preprocessed slice')
        else:
            try:
                wav16_meta = wav_metadata(wavs16[name])
                entry.update({
                    'wav16_frames': wav16_meta['frames'],
                    'wav16_sample_rate': wav16_meta['sample_rate'],
                    'wav16_channels': wav16_meta['channels'],
                })
                if wav16_meta['sample_rate'] != WAV_16K_RATE:
                    problem('invalid_16k_wav', name,
                            f"sample rate {wav16_meta['sample_rate']} != "
                            f'{WAV_16K_RATE}')
                if wav16_meta['channels'] != 1:
                    problem('invalid_16k_wav', name,
                            f"channels {wav16_meta['channels']} != 1")
            except ValueError as error:
                problem('invalid_16k_wav', name, str(error))

        if gt_meta and wav16_meta:
            expected16 = math.ceil(gt_meta['frames'] * WAV_16K_RATE / sample_rate)
            if wav16_meta['frames'] != expected16:
                problem('duration_mismatch', name,
                        f"16 kHz frames {wav16_meta['frames']} != expected "
                        f'{expected16} from {gt_meta["frames"]} @ {sample_rate} Hz')
            expected_feature = (
                wav16_meta['frames'] - HUBERT_RECEPTIVE_FIELD) // HUBERT_HOP + 1
            expected_f0 = wav16_meta['frames'] // F0_HOP + 1
            meta = feature_meta.get(name)
            if meta and meta['rows'] != expected_feature:
                problem('feature_shape_mismatch', name,
                        f"feature rows {meta['rows']} != expected "
                        f'{expected_feature} for {wav16_meta["frames"]} 16 kHz frames')
            if f0:
                for kind, meta in (
                        ('coarse', f0_meta.get(('coarse', name))),
                        ('nsf', f0_meta.get(('nsf', name)))):
                    if meta and meta['rows'] != expected_f0:
                        problem('f0_shape_mismatch', name,
                                f"{kind} rows {meta['rows']} != expected "
                                f'{expected_f0} for {wav16_meta["frames"]} '
                                '16 kHz frames')

        if name not in features:
            problem('missing_feature', name,
                    f'no {FEATURE_DIRECTORIES[version]}/{name}.npy')
        if f0:
            has_coarse, has_nsf = name in f0a, name in f0b
            if not has_coarse and not has_nsf:
                source16 = exp_dir / '1_16k_wavs' / f'{name}.wav'
                historical = historical_unvoiced.get(name)
                historical_local = (
                    historical is not None
                    and _same_path(historical['path'], source16))
                current = (unvoiced_evidence.get(name)
                           if unvoiced_evidence is not None else None)
                if (current is not None
                        and _unvoiced_evidence_valid(current, source16)
                        and name in wavs16 and name in features):
                    entry['f0_exclusion'] = 'unvoiced-f0'
                    exclusions.append({
                        'name': name,
                        'reason': 'unvoiced-f0',
                        'evidence': (f"current-run log_offset="
                                     f"{current['log_offset']} sha256="
                                     f"{current['sha256']} {current['line']}"),
                    })
                elif unvoiced_evidence is not None:
                    detail = ('current extraction evidence does not bind this '
                              'slice to its pre-extraction source; rerun extraction')
                    if current is not None:
                        detail += (f" reason={current.get('reason') or 'evidence mismatch'}"
                                   f" expected_sha256={current.get('expected_sha256')}"
                                   f" observed_sha256={current.get('observed_sha256')}"
                                   f" source_set_matches={current.get('source_set_matches')}")
                    problem('unverified_exclusion', name, detail)
                elif historical_local:
                    problem('unverified_exclusion', name,
                            'historical log only; rerun extraction so the skip '
                            f"is bound to current bytes: {historical['line']}")
                else:
                    problem('missing_f0', name,
                            'no F0 pair and no current all-zero-pitch evidence')
            elif not (has_coarse and has_nsf):
                problem('missing_f0', name,
                        f'partial F0 pair: coarse={has_coarse} nsf={has_nsf}')
        complete = (name in wavs16 and name in features
                    and entry['f0_exclusion'] is None
                    and (not f0 or (name in f0a and name in f0b)))
        entry['missing'] = [
            label for label, present in (
                ('wav_16k', name in wavs16),
                ('feature', name in features),
                ('f0_coarse', not f0 or name in f0a),
                ('f0_nsf', not f0 or name in f0b),
            ) if not present
        ]
        if complete:
            expected.add(name)
        slices.append(entry)

    for name in sorted(set(wavs16) - set(gt)):
        problem('orphan_16k_wav', name,
                '16 kHz WAV has no 0_gt_wavs counterpart')
    for name in sorted(set(features) - set(wavs16)):
        problem('orphan_feature', name,
                'feature npy has no 1_16k_wavs source')
    if f0:
        for name in sorted((set(f0a) | set(f0b)) - set(wavs16)):
            problem('orphan_f0', name,
                    'F0 npy has no 1_16k_wavs source')

    rows = filelist_rows
    source = 'supplied'
    if rows is None and read_filelist:
        filelist_path = exp_dir / 'filelist.txt'
        if filelist_path.is_file():
            rows = filelist_path.read_text(encoding='utf-8').splitlines()
            source = 'existing'
        else:
            source = None
    in_filelist = set()
    row_count = 0
    if rows is not None:
        arity = 5 if f0 else 3

        def listed(field, expected, label, name):
            try:
                actual = _listed_path(field, path_base)
            except ValueError as error:
                problem('invalid_filelist_path', name, f'{label}: {error}')
                return
            expected = Path(expected)
            if not expected.is_file():
                problem('filelist_missing_product', name,
                        f'{label} is missing: {expected}')
            elif not _same_path(actual, expected):
                problem('foreign_filelist_path', name,
                        f'{label} {actual} is not {expected}')

        for index, line in enumerate(rows, 1):
            if not line.strip():
                continue
            row_count += 1
            parts = line.split('|')
            if len(parts) != arity:
                problem('invalid_filelist_row', f'line {index}',
                        f'expected {arity} fields, got {len(parts)}')
                continue
            gt_name = Path(parts[0]).name
            gt_stem = gt_name[:-len('.wav')] if gt_name.endswith('.wav') else gt_name
            if gt_stem not in gt:
                problem('unknown_filelist_row', gt_stem,
                        'filelist row does not name a preprocessed slice')
                continue
            if gt_stem in in_filelist:
                problem('duplicate_filelist_row', gt_stem,
                        'slice appears more than once in the filelist')
            in_filelist.add(gt_stem)
            listed(parts[0], gt[gt_stem], 'gt', gt_stem)
            listed(parts[1], feature_dir / f'{gt_stem}.npy', 'feature', gt_stem)
            if f0:
                listed(parts[2],
                       exp_dir / F0_COARSE_DIR / f'{gt_stem}{F0_SUFFIX}',
                       'f0_coarse', gt_stem)
                listed(parts[3],
                       exp_dir / F0_NSF_DIR / f'{gt_stem}{F0_SUFFIX}',
                       'f0_nsf', gt_stem)
        for name in sorted(expected - in_filelist):
            problem('filelist_missing_row', name,
                    'complete slice has no filelist row')
        accepted = [
            entry for entry in slices
            if entry['name'] in in_filelist
            and entry['sampler_status'] == 'accepted']
        retired = [
            entry for entry in slices
            if entry['name'] in in_filelist
            and entry['sampler_status'] == 'excluded']
        if not accepted:
            problem('no_effective_sampler_rows', 'sampler',
                    f'{len(in_filelist)} filelist row(s), none inside '
                    f'{boundaries[0]} < length <= {boundaries[-1]}')
    else:
        accepted = []
        retired = []
    if not expected:
        problem('no_training_rows', 'filelist',
                'no complete slice can enter training')
    for entry in slices:
        entry['filelist'] = None if rows is None else entry['name'] in in_filelist
        entry['retrieval_vectors'] = entry['feature_rows']

    retrieval_vectors = sum(meta['rows'] for meta in feature_meta.values())
    excluded_names = {item['name'] for item in exclusions}
    evidence = {
        'exp_dir': str(exp_dir),
        'version': version,
        'f0': f0,
        'hop_length': hop_length,
        'feature_dir': str(feature_dir),
        'boundaries': list(boundaries),
        'products': {
            'gt_wavs': sorted(gt),
            'wavs_16k': sorted(wavs16),
            'features': sorted(features),
            'f0_coarse': sorted(f0a),
            'f0_nsf': sorted(f0b),
            'counts': {
                'gt_wavs': len(gt),
                'wavs_16k': len(wavs16),
                'features': len(features),
                'f0_coarse': len(f0a),
                'f0_nsf': len(f0b),
            },
            'missing': {
                'wavs_16k': sorted(set(gt) - set(wavs16)),
                'features': sorted(set(gt) - set(features)),
                'f0_coarse': (sorted(set(gt) - set(f0a) - excluded_names)
                              if f0 else []),
                'f0_nsf': (sorted(set(gt) - set(f0b) - excluded_names)
                           if f0 else []),
            },
        },
        'slices': slices,
        'exclusions': exclusions,
        'retrieval': {
            'feature_npys': len(features),
            'vectors': retrieval_vectors,
            'rows_by_feature': {
                name: meta['rows'] for name, meta in sorted(feature_meta.items())},
            'invalid_features': sorted(set(features) - set(feature_meta)),
            'not_in_filelist': (
                None if rows is None
                else sorted(set(features) - in_filelist)),
        },
        'filelist': {
            'source': source,
            'rows': None if rows is None else row_count,
            'members': None if rows is None else sorted(in_filelist),
            'expected': sorted(expected),
            'missing': None if rows is None else sorted(expected - in_filelist),
        },
        'sampler': {
            'accepted': len(accepted),
            'excluded': len(retired),
            'excluded_short': sum(
                1 for entry in retired
                if (entry['sampler_length'] or 0) <= boundaries[0]),
            'excluded_long': sum(
                1 for entry in retired
                if (entry['sampler_length'] or 0) > boundaries[-1]),
            'effective_rows': None if rows is None else len(accepted),
        },
        'problems': problems,
    }
    if problems:
        raise TrainingProductError(problems, evidence)
    return evidence


def write_filelist(exp_dir, version, f0=True, rows=None):
    """Write RVC's training filelist atomically, as the WebUI does."""
    exp_dir = Path(exp_dir)
    lines = planned_filelist_rows(exp_dir, version, f0=f0) if rows is None else list(rows)
    if not lines:
        raise SystemExit(f'no usable feature rows in {exp_dir}')
    target = exp_dir / 'filelist.txt'
    partial = exp_dir / 'filelist.txt.partial'
    partial.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.replace(partial, target)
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
    parser.add_argument('--target-steps', type=int, default=0,
                        help='if > 0, choose the epoch count from the slice count '
                             'so training reaches about this many steps (overrides --epochs)')
    parser.add_argument('--min-epochs', type=int, default=40)
    parser.add_argument('--max-epochs', type=int, default=500)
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

    feature_dir = exp_dir / ('3_feature768' if args.version == 'v2' else '3_feature256')
    feature_dirs = [feature_dir, exp_dir / '2a_f0', exp_dir / '2b-f0nsf'] if args.f0 else [feature_dir]
    have_features = all(d.is_dir() and any(d.iterdir()) for d in feature_dirs)
    unvoiced_evidence = None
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
            log_path = exp_dir / 'extract_f0_feature.log'
            log_offset = log_path.stat().st_size if log_path.is_file() else 0
            source_snapshot = snapshot_unvoiced_sources(exp_dir)
            code = stream([str(args.python), '-m', 'train.dataset.extract_f0', 'cuda',
                           '1', '0', args.gpus.split('-')[0], str(exp_dir), 'True'], rvc)
            if code:
                raise SystemExit(f'f0 extraction failed with {code}')
            unvoiced_evidence = capture_unvoiced_evidence(
                exp_dir, log_offset, source_snapshot)
            require_output(exp_dir / '2a_f0', 'f0 extraction')
            require_output(exp_dir / '2b-f0nsf', 'f0 extraction')
        print('stage: feature', flush=True)
        code = stream([str(args.python), '-m', 'train.dataset.extract_hubert_feature',
                       'cuda', '1', '0', args.gpus.split('-')[0], str(exp_dir),
                       args.version, 'True'], rvc)
        if code:
            raise SystemExit(f'HuBERT extraction failed with {code}')
        require_output(feature_dir, 'HuBERT extraction')

    hop_length = effective_hop_length(rvc, exp_dir, args.rate, args.version)
    planned = planned_filelist_rows(exp_dir, args.version, f0=bool(args.f0))
    try:
        products = reconcile_training_products(
            exp_dir, version=args.version, f0=bool(args.f0),
            hop_length=hop_length, sample_rate=rate,
            filelist_rows=planned, path_base=rvc,
            unvoiced_evidence=unvoiced_evidence)
    except TrainingProductError as error:
        for item in error.problems:
            print(f'[rvc_step] [reconcile] [FAIL] {item["code"]} '
                  f'{item["name"]}: {item["detail"]}', flush=True)
        raise SystemExit(str(error))
    for item in products['exclusions']:
        print(f'[rvc_step] [reconcile] [EXCLUSION] {item["name"]}: '
              f'{item["reason"]} ({item["evidence"]})', flush=True)
    for item in products['slices']:
        if item['sampler_status'] == 'excluded':
            print(f'[rvc_step] [reconcile] [EXCLUDED] {item["name"]}: '
                  f'bytes={item["gt_bytes"]} length={item["sampler_length"]} '
                  f'reason={item["sampler_reason"]}', flush=True)
    sampler = products['sampler']
    retrieval = products['retrieval']
    print(f'[rvc_step] [reconcile] slices={len(products["slices"])} '
          f'filelist_rows={products["filelist"]["rows"]} '
          f'sampler_accepted={sampler["accepted"]} '
          f'excluded_short={sampler["excluded_short"]} '
          f'excluded_long={sampler["excluded_long"]} '
          f'exclusions={len(products["exclusions"])} '
          f'retrieval_npys={retrieval["feature_npys"]} '
          f'retrieval_vectors={retrieval["vectors"]}', flush=True)
    rows = write_filelist(exp_dir, args.version, f0=bool(args.f0), rows=planned)
    print(f'[rvc_step] filelist rows={rows}', flush=True)
    if args.fresh:
        # Destructive cleanup happens only after every input product passed
        # reconciliation, so an invalid reuse cannot erase a good checkpoint.
        for stale in list(exp_dir.glob('G_*.pth')) + list(exp_dir.glob('D_*.pth')):
            stale.unlink()
        (rvc / 'assets' / 'weights' / f'{exp}.pth').unlink(missing_ok=True)

    (rvc / 'assets' / 'weights').mkdir(parents=True, exist_ok=True)
    total = args.epochs
    if args.target_steps > 0:
        total = auto_epochs(sampler['accepted'], batch, args.target_steps,
                            args.min_epochs, args.max_epochs)
        print(f'[rvc_step] epochs {args.epochs} -> {total} for {sampler["accepted"]} '
              f'slices, batch {batch}, target {args.target_steps} steps', flush=True)
    save_every = args.save_every or total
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
