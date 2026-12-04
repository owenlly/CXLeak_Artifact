"""Decode the fixed benchmark payload using the original analysis rules."""
import csv
import math
from pathlib import Path
import re
from statistics import mean

SCOPES = ('cross-process', 'cross-vm')
ARCHIVED_SCOPES = (*SCOPES, 'cross-machine')
# Devices that reviewers cannot access; summarized only from reference_data.
ARCHIVED_DEVICES = ('fpga-cxl',)
TRIAL_COUNTS = {'cross-process': 10, 'cross-vm': 10, 'cross-machine': 5}
HEADER = '10' * 8
TAIL = '1100' * 4
SUCCESS = re.compile(r'Success - Bandwidth:\s*([\d.]+)\s*bps,\s*Lowest Error Rate:\s*([\d.]+)%')


def distance(pattern, text):
    """Exact Levenshtein distance, using integer bit vectors."""
    if not pattern:
        return len(text)
    masks = {}
    for i, char in enumerate(pattern):
        masks[char] = masks.get(char, 0) | (1 << i)
    mask = (1 << len(pattern)) - 1
    high = 1 << (len(pattern) - 1)
    positive, negative, score = mask, 0, len(pattern)
    for char in text:
        equal = masks.get(char, 0)
        vertical = equal | negative
        horizontal = (((equal & positive) + positive) ^ positive) | equal
        plus = negative | ~(horizontal | positive)
        minus = positive & horizontal
        score += bool(plus & high) - bool(minus & high)
        plus = (plus << 1) | 1
        minus <<= 1
        positive = (minus | ~(vertical | plus)) & mask
        negative = plus & vertical
    return score


def decode(path, payload, scope, *, device='asic-cxl-1', lengths=None, offsets=None):
    times, values = [], []
    for line in Path(path).read_text().splitlines():
        match = re.fullmatch(r'\s*(\d+) ns: ([\d.]+) cycles\s*', line)
        if match:
            times.append(int(match[1]))
            values.append(float(match[2]))
    if not times or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError('Missing or nonmonotonic receiver samples')
    if len(payload) != 2048 or set(payload) - {'0', '1'}:
        raise ValueError('Expected the fixed 2048-bit benchmark payload')
    # The original receiver scales TSC cycles before printing its legacy label.
    binary = [int(value > 400) for value in values]
    if lengths is None:
        lengths, offsets = (([1, 2, 3, 4], range(3)) if scope == 'cross-process'
                            else ([2, 3, 4, 5], range(1, 3)))
        if device == 'asic-cxl-2' and scope == 'cross-vm':
            lengths = [1, 2, 3, 4]
    best = {'success': False, 'samples': len(times), 'bandwidth_bps': 0., 'error_rate_pct': 100.}
    candidates = []
    for length in lengths:
        for offset in offsets:
            minimum, maximum = length - offset, length + offset
            if minimum <= 0:
                continue
            decoded, stamps = [], []
            hi = lo = 0
            for index, bit in enumerate(binary):
                if lo > maximum: lo = 0
                if hi > maximum: hi = 0
                if bit:
                    lo = 0
                    hi += 1
                if hi >= minimum:
                    decoded.append('1'); stamps.append(times[index]); hi = 0
                if not bit:
                    hi = 0
                    lo += 1
                if lo >= minimum:
                    decoded.append('0'); stamps.append(times[index]); lo = 0
            message = ''.join(decoded)
            begin, end = message.find(HEADER), message.rfind(TAIL)
            if begin < 0 or end <= begin or stamps[end] <= stamps[begin]:
                continue
            received = message[begin + len(HEADER):end]
            error = distance(payload, received) / len(payload)
            duration = (stamps[end] - stamps[begin]) / 1e9
            candidate = {'bandwidth_bps': len(received) / duration,
                         'error_rate_pct': error * 100, 'bit_length': length,
                         'bit_offset': offset, 'received_bits': len(received),
                         'duration_s': duration}
            candidates.append(candidate)
            if error * 100 < best['error_rate_pct']:
                best = {**candidate, 'success': True, 'samples': len(times)}
    best['candidates'] = candidates
    return best


def archived_trials(root, scope):
    sections = (root / scope / 'results.log').read_text().split('===== Covert Channel Single Bit Interpreter =====')[1:]
    trials = []
    for attempt, section in enumerate(sections, 1):
        matches = SUCCESS.findall(section)
        if len(matches) > 1:
            raise ValueError('Multiple successes in one archived attempt')
        if matches:
            bandwidth, error = matches[0]
            trials.append({'attempt': attempt, 'bandwidth_bps': float(bandwidth),
                           'error_rate_pct': float(error)})
    if len(trials) != TRIAL_COUNTS[scope]:
        raise ValueError(f'Expected {TRIAL_COUNTS[scope]} archived successes for {scope}')
    return trials


def archived_attempts(root, scope):
    return (root / scope / 'results.log').read_text().count('===== Covert Channel Single Bit Interpreter =====')


def summarize(scope, trials, attempts, device='asic-cxl-1'):
    if len(trials) != TRIAL_COUNTS[scope] or attempts < len(trials):
        raise ValueError(f'{scope} requires {TRIAL_COUNTS[scope]} decoded trials')
    for row in trials:
        if not math.isfinite(row['bandwidth_bps']) or row['bandwidth_bps'] <= 0:
            raise ValueError('Invalid bandwidth')
        if not math.isfinite(row['error_rate_pct']) or not 0 <= row['error_rate_pct'] < 100:
            raise ValueError('Invalid decoded error rate')
    return {'device': 'Pool-CXL' if scope == 'cross-machine' else device.upper(),
            'scope': scope, 'successful_trials': len(trials),
            'attempts': attempts, 'bandwidth_kbps': mean(r['bandwidth_bps'] for r in trials) / 1000,
            'error_rate_pct': mean(r['error_rate_pct'] for r in trials)}


def write_csv(path, rows):
    with Path(path).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
