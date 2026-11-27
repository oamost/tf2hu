"""One-screen status of the RVC training run (read-only).

    python -m run.rvc_status            # once
    watch -n 30 python -m run.rvc_status  # live

Reads the last record per speaker from paths.LOG (written by run/rvc_train.py) and
the GPU memory from nvidia-smi.
"""
import re
import subprocess

from common import paths

FIELD = re.compile(r'(\w+)=(\S+)')


def last_records(log_path, session=None):
    """Records of one session (default: the session of the newest log line)."""
    lines = [l for l in log_path.read_text(errors='replace').splitlines() if '[RVC]' in l]
    if session is None and lines:
        session = lines[-1].split('] [')[1]
    latest, finished = {}, {}
    for line in lines:
        if f'[{session}]' not in line:
            continue
        fields = dict(FIELD.findall(line.split('] ', 3)[-1]))
        speaker = fields.get('speaker')
        if not speaker:
            continue
        stamp = line[1:26]
        if fields.get('event') == 'finish':
            finished[speaker] = (stamp, fields.get('stage'), line)
        else:
            latest[speaker] = (stamp, fields)
            finished.pop(speaker, None)  # a restart supersedes an old finish
    return latest, finished


def hms(seconds):
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return '-'
    return f'{seconds // 3600}h{seconds % 3600 // 60:02d}m'


def main():
    latest, finished = last_records(paths.LOG)
    print(f'{"speaker":<14}{"state":<10}{"epoch":<11}{"loss_g":<8}{"loss_d":<8}{"eta":<8}{"vram":<7}last log')
    for speaker in sorted(set(latest) | set(finished)):
        if speaker in finished:
            stamp, stage, line = finished[speaker]
            state = 'DONE' if stage == 'done' else 'FAILED'
            print(f'{speaker:<14}{state:<10}{"":<11}{"":<8}{"":<8}{"":<8}{"":<7}{stamp}')
            if state == 'FAILED':
                print('    ' + line.split('detail=', 1)[-1][:150])
            continue
        stamp, f = latest[speaker]
        epoch = f'{f.get("epoch", "?")}/{f.get("total_epochs", "?")}'
        print(f'{speaker:<14}{f.get("stage", "?"):<10}{epoch:<11}{f.get("loss_g", "-"):<8}'
              f'{f.get("loss_d", "-"):<8}{hms(f.get("eta_s")):<8}{f.get("vram_mib", "-"):<7}{stamp}')
    gpu = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total,utilization.gpu',
                          '--format=csv,noheader'], capture_output=True, text=True).stdout.strip()
    print(f'\nGPU: {gpu}')
    models = sorted(p.parent.name for p in paths.RVC_MODELS.glob('*/model.pth'))
    print(f'exported models ({len(models)}): {", ".join(models) or "-"}')


if __name__ == '__main__':
    main()
