import hashlib
import json

from .errors import InputError


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def read_json(raw):
    def object_pairs(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("重复键")
        return result

    def constant(_):
        raise ValueError("非有限值")

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs, parse_constant=constant)
        return value
    except (ValueError, RecursionError) as exc:
        raise InputError("无法读取 UTF-8 JSON，检查重复键或非法值") from exc
