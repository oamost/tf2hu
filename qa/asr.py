"""Two-pass ASR for the unresolved stock voice files; preserve raw model wording."""

import csv
import datetime as dt
import math
import os
import re
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from srctools.vpk import VPK


ROOT = Path('/private/tf2hu')
SOURCE = ROOT / 'bin/staging/lines.tsv'
TARGET = ROOT / os.environ.get('TF2_ASR_OUTPUT', 'bin/staging/asr_unresolved.tsv')
SCRATCH = ROOT / 'thirdparty/tmp/asr'
MODEL = ROOT / 'thirdparty/asr' / os.environ.get('TF2_ASR_MODEL', 'distil-large-v3')
VPK_PATH = Path('/private/SteamLibrary/steamapps/common/Team Fortress 2/tf/tf2_sound_vo_english_dir.vpk')
HEADER = ['id', 'transcript', 'transcript_alt', 'rms_db', 'verdict_hint']
SESSION = 'asr-subagent-85'


def log(level, event, **data):
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    detail = ' '.join(f'{key}={str(value).replace(chr(10), " ")!r}' for key, value in data.items())
    with (ROOT / 'log.txt').open('a') as stream:
        stream.write(f'[{timestamp}] [{SESSION}] [ASR] [{level}] {event} {detail}\n')


def verdict(primary, alternate, file_id):
    nonverbal_cue = not any(term in file_id.lower() for term in ('sudden_death', 'warcry')) and any(token in file_id.lower() for token in
                         ('laugh', 'pain', 'death', 'scream', 'grunt', 'groan', 'cheer', 'cry', 'yell', 'snore'))
    if primary and alternate:
        if 'pyro' in file_id.lower() or file_id.startswith('bot_worker/'):
            return 'unsure', 'muffled-or-robotic-speech-requires-listening'
        if nonverbal_cue:
            return 'unsure', 'nonverbal-name-with-ASR-text-requires-listening'
        first_words = set(re.findall(r"[a-z']+", primary.casefold())) - {'a', 'an', 'the', 'i', 'you', 'and', 'oh'}
        second_words = set(re.findall(r"[a-z']+", alternate.casefold())) - {'a', 'an', 'the', 'i', 'you', 'and', 'oh'}
        if not first_words.intersection(second_words) and primary.casefold() != alternate.casefold():
            return 'unsure', 'no-shared-content-word-across-decodings'
        return 'words', 'both-decodings-return-words'
    if not primary and not alternate and nonverbal_cue:
        return 'wordless', 'both-decodings-empty-and-nonverbal-name'
    if not primary and not alternate:
        return 'unsure', 'both-decodings-empty-but-no-confirmed-nonverbal-cue'
    return 'unsure', 'one-decoding-empty-or-disagrees-on-words'


def transcript(model, audio_file, *, alternate):
    options = dict(language='en', task='transcribe', vad_filter=False,
                   condition_on_previous_text=False, temperature=0, beam_size=1 if alternate else 5)
    if alternate:
        options['initial_prompt'] = 'Team Fortress 2. Scout, Soldier, Pyro, Demoman, Heavy, Engineer, Medic, Sniper, Spy. RED, BLU, Mann.'
    segments, _ = model.transcribe(str(audio_file), **options)
    return ''.join(segment.text for segment in segments).strip().replace('\t', ' ').replace('\n', ' ')


def select_ids(rows, extra_ids):
    rows = list(rows)
    all_ids = {row['id'] for row in rows}
    if not set(extra_ids) <= all_ids:
        raise ValueError('Extra ids not found in source manifest')
    selected = [row['id'] for row in rows if row['verdict'] == 'asr']
    selected.extend(file_id for file_id in extra_ids if file_id not in selected)
    return selected


def main():
    with SOURCE.open(newline='') as stream:
        extra_ids = [file_id for file_id in os.environ.get('TF2_ASR_EXTRA', '').split(',') if file_id]
        input_ids = select_ids(csv.DictReader(stream, delimiter='\t'), extra_ids)
    if len(input_ids) != len(set(input_ids)):
        raise ValueError('Duplicate ASR input ids')
    if not (MODEL / 'model.bin').is_file():
        raise FileNotFoundError(MODEL / 'model.bin')
    if TARGET.exists():
        with TARGET.open(newline='') as stream:
            reader = csv.DictReader(stream, delimiter='\t')
            if reader.fieldnames != HEADER:
                raise ValueError('Existing output header differs')
            completed = [row['id'] for row in reader]
        if completed != input_ids[:len(completed)]:
            raise ValueError('Existing output is not an input prefix')
    else:
        completed = []
        with TARGET.open('w', newline='') as stream:
            csv.writer(stream, delimiter='\t').writerow(HEADER)

    device = os.environ.get('TF2_ASR_DEVICE', 'cpu')
    compute_type = 'float16' if device == 'cuda' else 'int8'
    model = WhisperModel(str(MODEL), device=device, compute_type=compute_type, cpu_threads=os.cpu_count())
    log('INFO', 'model-loaded', model=str(MODEL), bytes=(MODEL / 'model.bin').stat().st_size,
        device=f'{device}/{compute_type}', output=str(TARGET), input_count=len(input_ids), resumed=len(completed))
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with VPK(str(VPK_PATH)) as archive:
        for index, file_id in enumerate(input_ids[len(completed):], start=len(completed) + 1):
            audio_file = SCRATCH / ('clip' + Path(file_id).suffix)
            try:
                audio_file.write_bytes(archive['sound/vo/' + file_id].read())
                samples = decode_audio(str(audio_file), sampling_rate=16000)
                power = float(np.mean(samples.astype(np.float64)**2)) if len(samples) else 0.0
                rms = 20 * math.log10(max(math.sqrt(power), 1e-12))
                first = transcript(model, audio_file, alternate=False)
                second = transcript(model, audio_file, alternate=True)
                hint, reason = verdict(first, second, file_id)
                with TARGET.open('a', newline='') as stream:
                    csv.writer(stream, delimiter='\t').writerow([file_id, first, second, f'{rms:.2f}', hint])
                log('INFO', 'line', index=index, id=file_id, hint=hint, reason=reason,
                    first=first, alternate=second, rms_db=f'{rms:.2f}')
            except Exception as error:
                log('FAIL', 'line', index=index, id=file_id, error=repr(error))
                raise
            finally:
                audio_file.unlink(missing_ok=True)
    log('INFO', 'complete', transcribed=len(input_ids))


if __name__ == '__main__':
    main()
