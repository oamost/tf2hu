"""Read-only, attachable plain-terminal RVC training progress from log.txt."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import time


ROOT = Path(__file__).resolve().parents[1]
LINE = re.compile(
    r'^\[(?P<when>[^]]+)\] \[(?P<session>[^]]+)\] \[RVC\] \[(?:INFO|WARN|ERROR)\] '
    r'event=\w+ speaker=(?P<speaker>[a-z0-9_-]+) '
    r'stage=(?P<stage>preprocess|feature|train|index|done|failed) '
    r'epoch=(?P<epoch>\d+) total_epochs=(?P<total>\d+) '
    r'loss_g=(?P<g>\S+) loss_d=(?P<d>\S+) '
    r'elapsed_s=(?P<elapsed>\d+) eta_s=(?P<eta>\S+) '
    r'(?:vram_mib=(?P<vram>\d+|-) )?detail=(?P<detail>.*)$'
)
PEAK = re.compile(r'peak_vram_mib=(\d+)')


def snapshot(log_path, now=None):
    """Render the last update for each speaker across sessions."""
    now = now or datetime.now(timezone.utc)
    latest = {}
    try:
        with Path(log_path).open(encoding='utf-8', errors='replace') as source:
            for line in source:
                match = LINE.match(line.rstrip('\n'))
                if match:
                    data = match.groupdict()
                    try:
                        when = datetime.fromisoformat(data['when'])
                        if when.tzinfo is None:
                            continue
                    except ValueError:
                        continue
                    latest[data['speaker']] = (when, data)
    except FileNotFoundError:
        pass
    if not latest:
        return 'No RVC training updates.'
    rows = []
    for speaker, (when, data) in sorted(latest.items()):
        age = max(0, int((now - when).total_seconds()))
        stale = ' STALE' if age > 120 and data['stage'] not in ('done', 'failed') else ''
        vram = data.get('vram') or '-'
        peak = PEAK.search(data.get('detail') or '')
        rows.append(f'{speaker} [{data["session"]}] stage={data["stage"]}{stale} '
                    f'epoch={data["epoch"]}/{data["total"]} '
                    f'loss_g={data["g"]} loss_d={data["d"]} '
                    f'elapsed={data["elapsed"]}s ETA={data["eta"]}s '
                    f'vram={vram}MiB'
                    + (f' peak={peak.group(1)}MiB' if peak else '')
                    + f' age={age}s')
    return '\n'.join(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log-path', type=Path, default=ROOT / 'log.txt')
    parser.add_argument('--follow', action='store_true', help='refresh snapshot every second')
    args = parser.parse_args(argv)
    try:
        while True:
            print(snapshot(args.log_path), flush=True)
            if not args.follow:
                return 0
            time.sleep(1)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
