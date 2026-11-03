"""Read-only Data-Juicer mappers for DroneRF CSV and MMAUD sensor files."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from data_juicer.ops.base_op import OPERATORS, Mapper
from PIL import Image


@OPERATORS.register_module('dronerf_stream_mapper')
class DroneRFStreamMapper(Mapper):
    """Parse all RF values, recording non-overlapping windows and numeric anomalies."""

    def __init__(self, window_size=10000, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.window_size = int(window_size)
        if self.window_size <= 0:
            raise ValueError('window_size must be positive')

    def process_single(self, sample):
        path = Path(sample['file_path'])
        windows, errors = [], []
        count, invalid, nonfinite = 0, 0, 0
        pending = ''
        buf = []

        def flush_window():
            nonlocal buf
            if not buf:
                return
            arr = np.asarray(buf, dtype=np.float64)
            finite = arr[np.isfinite(arr)]
            windows.append({'start': count - len(buf), 'length': len(buf), 'finite_count': len(finite),
                            'values_sha256_float64_le': hashlib.sha256(arr.astype('<f8').tobytes()).hexdigest(),
                            'min': float(finite.min()) if len(finite) else None,
                            'max': float(finite.max()) if len(finite) else None,
                            'mean': float(finite.mean()) if len(finite) else None})
            buf = []

        def consume(token):
            nonlocal count, invalid, nonfinite
            token = token.strip()
            if not token:
                invalid += 1
                value = float('nan')
            else:
                try:
                    value = float(token)
                except ValueError:
                    invalid += 1
                    value = float('nan')
            if not math.isfinite(value):
                nonfinite += 1
            buf.append(value)
            count += 1
            if len(buf) == self.window_size:
                flush_window()

        try:
            with path.open(encoding='utf8', newline=None) as f:
                while block := f.read(1024 * 1024):
                    parts = (pending + block).replace('\n', ',').split(',')
                    pending = parts.pop()
                    for token in parts:
                        consume(token)
                if pending.strip():
                    consume(pending)
            flush_window()
        except Exception as exc:
            errors.append('READ_ERROR:' + str(exc))
        if not count:
            errors.append('EMPTY_FILE')
        if invalid:
            errors.append('INVALID_VALUES')
        if nonfinite:
            errors.append('NONFINITE_VALUES')
        sample['result_json'] = json.dumps({'value_count': count, 'invalid_values': invalid, 'nonfinite_values': nonfinite,
                                             'quality_tags': errors, 'windows': windows}, allow_nan=False)
        return sample


@OPERATORS.register_module('mmaud_sensor_mapper')
class MMAUDSensorMapper(Mapper):
    """Decode camera images or parse point arrays; preserve empty arrays and errors."""

    def process_single(self, sample):
        path = Path(sample['file_path'])
        result = {'quality_tags': []}
        try:
            if sample['modality'] == 'camera':
                with Image.open(path) as image:
                    image.load()
                    result.update(width=image.width, height=image.height, image_mode=image.mode, format=image.format)
            else:
                array = np.load(path, allow_pickle=False, mmap_mode='r')
                result.update(shape=list(array.shape), dtype=str(array.dtype), size=int(array.size))
                if not np.issubdtype(array.dtype, np.number):
                    result['quality_tags'].append('NON_NUMERIC_ARRAY')
                else:
                    result['nonfinite_values'] = int(np.count_nonzero(~np.isfinite(array)))
                    if result['nonfinite_values']:
                        result['quality_tags'].append('NONFINITE_VALUES')
                if not array.size:
                    result['quality_tags'].append('EMPTY_ARRAY')
        except Exception as exc:
            result['quality_tags'].append('READ_ERROR:' + str(exc))
        sample['result_json'] = json.dumps(result, ensure_ascii=False, allow_nan=False)
        return sample
