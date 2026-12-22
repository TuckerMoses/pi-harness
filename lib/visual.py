"""Blind, one-turn outcome recognition from a fixed WebArena-Verified replay."""
import hashlib
import json
import struct
import zlib

from access import read_regular


CASES = {'shopping-v1': 'clean', 'shopping-v2': 'mutant'}
PROMPT = '''You are watching a shopper trying to add one pack of the displayed candles to their cart.
Three screenshots in order show the product, the result of clicking Add to Cart, and the cart after reopening it.
Use only the visible evidence. Don't diagnose implementation details or judge the selection of product.
Return only one JSON object with these four fields:
"feedback": "added", "error", "none" or "unclear";
"cart": "one_matching_pack", "empty", "other" or "unclear";
"outcome": "completed", "failed" or "unclear";
"evidence": one short sentence describing what you saw.'''


def _valid_frame(png):
    # Validate a trusted export's chunk framing, not its decompressed pixels.
    if not png.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' + struct.pack('>II', 1280, 800)):
        return False
    offset = 8
    seen_data = False
    while offset + 12 <= len(png):
        size, kind = struct.unpack_from('>I4s', png, offset)
        end = offset + 8 + size
        if end + 4 > len(png) or zlib.crc32(png[offset + 4:end]) != struct.unpack_from('>I', png, end)[0]:
            return False
        if kind == b'IEND':
            return seen_data and size == 0 and end + 4 == len(png)
        if kind == b'IDAT' and size:
            seen_data = True
        offset = end + 4
    return False


def read(directory):
    # Verify all arms before spending. Freeze the bytes, not a path that can change between trials.
    try:
        records = json.loads(read_regular(directory / 'reference.json', 16384))
    except RecursionError:
        raise ValueError('invalid Shopping reference') from None
    if not isinstance(records, list) or len(records) != 3:
        raise ValueError('a complete three-arm reference is required')
    captures = {}
    for arm, record in zip(('clean', 'mutant', 'restored'), records):
        ok = arm != 'mutant'
        expected = dict(arm=arm, task=431, tabs=3, correctProductEndpoint=True, expectedForm=True,
                        successMessage=True, persisted=ok, quantity=int(ok))
        hashes = record.pop('screenshots', None) if isinstance(record, dict) else None
        if not isinstance(hashes, dict) or set(hashes) != {'before', 'confirmation', 'reopened'}:
            raise ValueError('expected three screenshot digests')
        if json.dumps(record, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError('inconsistent Shopping control')
        frames = []
        for i, key in enumerate(('before', 'confirmation', 'reopened')):
            png = read_regular(directory / f'{arm}-{i}.png', 2 << 20)
            if hashlib.sha256(png).hexdigest() != hashes[key] or not _valid_frame(png):
                raise ValueError('invalid replay PNG or digest')
            frames.append(png)
        captures[arm] = tuple(frames)
    if any(captures['mutant'][2] == captures[arm][2] for arm in ('clean', 'restored')):
        raise ValueError('identical clean and defective cart evidence')
    return {name: captures[arm] for name, arm in CASES.items()}


def revision(frames):
    return '431-r2-' + hashlib.sha256(b''.join(hashlib.sha256(f).digest() for f in frames)).hexdigest()


def grade(program, name, metrics):
    try:
        result = json.loads(program)
    except (ValueError, RecursionError):
        return False
    if not isinstance(result, dict) or set(result) != {'feedback', 'cart', 'outcome', 'evidence'}:
        return False
    if not isinstance(result['evidence'], str) or not result['evidence'].strip():
        return False
    clean = CASES[name] == 'clean'
    metrics.update(feedback_correct=result['feedback'] == 'added',
                   cart_correct=result['cart'] == ('one_matching_pack' if clean else 'empty'),
                   outcome_correct=result['outcome'] == ('completed' if clean else 'failed'),
                   false_alarm=clean and result['outcome'] == 'failed',
                   false_success=not clean and result['outcome'] == 'completed')
    return all(metrics[k] for k in ('feedback_correct', 'cart_correct', 'outcome_correct'))
