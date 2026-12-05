import re

from .errors import InputError

IDENTITY = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
LIMIT = 10**12


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise InputError("对象字段不符合约定：" + "、".join(required))
    return value


def token(value):
    if type(value) is not str or not IDENTITY.fullmatch(value):
        raise InputError("标识必须以小写字母开头，最多 48 个小写字母、数字或连字符")
    return value


CHECKSUM = re.compile(r"[0-9a-f]{64}\Z")


def checksum(value):
    if type(value) is not str or not CHECKSUM.fullmatch(value):
        raise InputError("内容标识须为 64 位小写十六进制摘要")
    return value


def text(value, length=160):
    if type(value) is not str or not 1 <= len(value.strip()) <= length or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise InputError(f"文字须为 1–{length} 个字符，且不得包含控制字符")
    return value.strip()


def integer(value, minimum=-LIMIT, maximum=LIMIT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise InputError(f"需要 {minimum} 至 {maximum} 的整数")
    return value


def sequence(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise InputError(f"需要数组，容量为 {limit}")
    return value


def paired_bounds(low, high):
    low, high = integer(low), integer(high)
    if low > high:
        raise InputError("区间下界不能大于上界")
    return low, high
