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
import json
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


def child_env():
    env = os.environ.copy()
    env.update(
        TMPDIR=str(ROOT / 'thirdparty' / 'tmp'),
        HF_HOME=str(ROOT / 'thirdparty' / 'hf-cache'),
        PYTHONDONTWRITEBYTECODE='1',
        PYTHONUNBUFFERED='1',
    )
    env.pop('CUDA_VISIBLE_DEVICES', None)
    return env


def stream(command, cwd, on_line=None):
    """Run a child with merged stderr, echo it, and offer each line to a parser."""
    print(f'[rvc_step] $ {subprocess.list2cmdline(command)}', flush=True)
    child = subprocess.Popen(command, cwd=str(cwd), env=child_env(),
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
    """Create the experiment directory and its config.json, as the WebUI does."""
    exp_dir.mkdir(parents=True, exist_ok=True)
    config_path = exp_dir / 'config.json'
    if config_path.exists():
        return
    template = rvc / 'configs' / version / f'{rate}.json'
    if not template.is_file():
        raise SystemExit(f'no RVC config template for {version}/{rate}: {template}')
    data = json.loads(template.read_text(encoding='utf-8'))
    data.pop('speaker_info', None)
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=4,
                                     sort_keys=True) + '\n', encoding='utf-8')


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
    args = parser.parse_args(argv)

    rvc = args.rvc.resolve()
    if not (rvc / 'train' / 'train.py').is_file():
        raise SystemExit(f'not an RVC checkout: {rvc}')
    if not args.python.is_file():
        raise SystemExit(f'missing RVC python: {args.python}')

    train_dir = args.dataset / 'train'
    clips = sorted(p for p in train_dir.glob('*.wav')) if train_dir.is_dir() else []
    if not clips:
        raise SystemExit(f'no training wavs in {train_dir}')

    rate = RATES[args.rate]
    exp = f'tf2hu_{args.speaker}'
    exp_dir = rvc / 'logs' / exp
    prepare_experiment(rvc, exp_dir, args.rate, args.version)

    feature_dir = exp_dir / ('3_feature768' if args.version == 'v2' else '3_feature256')
    have_features = feature_dir.is_dir() and any(feature_dir.iterdir())
    if args.reuse_features and have_features:
        print(f'[rvc_step] reusing {feature_dir.name} with {len(list(feature_dir.iterdir()))} files',
              flush=True)
    else:
        print('stage: preprocess', flush=True)
        code = stream([str(args.python), 'train/preprocess.py', str(train_dir),
                       str(rate), str(args.nproc), str(exp_dir), 'False',
                       f'{args.per:.1f}'], rvc)
        if code:
            raise SystemExit(f'preprocess failed with {code}')

    total = args.epochs
    save_every = args.save_every or args.epochs
    print('stage: train', flush=True)
    state = {'epoch': 0, 'g': '-', 'd': '-'}

    def parse(line):
        epoch = parse_line(line, state)
        if epoch is not None:
            print(f'epoch: {epoch}/{total} loss_g={state["g"]} loss_d={state["d"]}',
                  flush=True)

    code = stream([str(args.python), 'train/train.py', '-e', exp, '-sr', args.rate,
                   '-f0', str(args.f0), '-bs', str(args.batch), '-g', args.gpus,
                   '-te', str(total), '-se', str(save_every), '-l', '1',
                   '-c', str(args.cache_gpu), '-sw', '1', '-v', args.version],
                  cwd=rvc, on_line=parse)
    if code:
        raise SystemExit(f'training failed with {code}')

    print('stage: index', flush=True)
    code = stream([str(args.python), 'train/train_index.py', exp, args.version,
                   str(args.output), str(args.index_cpu), 'single'], rvc)
    if code:
        print(f'[rvc_step] index build failed with {code}; continuing without an index',
              flush=True)

    weight = rvc / 'assets' / 'weights' / f'{exp}.pth'
    if not weight.is_file():
        raise SystemExit(f'training finished without exporting {weight}')
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / 'model.pth'
    staging = args.output / 'model.pth.partial'
    shutil.copyfile(weight, staging)
    os.replace(staging, target)
    indexes = sorted(exp_dir.glob('*.index'), key=lambda p: p.stat().st_mtime)
    if indexes:
        index_target = args.output / 'index.faiss'
        index_staging = args.output / 'index.faiss.partial'
        shutil.copyfile(indexes[-1], index_staging)
        os.replace(index_staging, index_target)
    print(f'[rvc_step] exported {target} ({target.stat().st_size} bytes) '
          f'from {len(clips)} clips', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
