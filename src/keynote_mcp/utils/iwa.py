"""Small, bounded codec for the IWA subset used by Keynote equation records.

Keep unknown protobuf fields and message info, including repeated fields and
multi-message archives. Write valid literal-only Snappy blocks for changed parts.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from struct import pack, unpack

LIMIT = 64 * 1024 * 1024


def check(condition: bool, reason: str = "Malformed or unsupported Keynote archive") -> None:
    if not condition:
        raise ValueError(reason)


def vint(n: int) -> bytes:
    check(0 <= n < 2**64)
    prefix = bytearray()
    while n > 127:
        prefix.append(128 | (n & 127))
        n >>= 7
    return bytes(prefix) + bytes([n])


def read_int(buf: bytes, pos: int) -> tuple[int, int]:
    n = 0
    for shift in range(0, 70, 7):
        check(pos < len(buf))
        tag = buf[pos]
        pos += 1
        n |= (tag & 127) << shift
        if tag < 128:
            check(n < 2**64)
            return n, pos
    raise ValueError("Invalid varint")


def _snappy(buf: bytes) -> bytes:
    length, i = read_int(buf, 0)
    check(length <= 65536)
    out = bytearray()
    while i < len(buf):
        kind, n = buf[i] & 3, buf[i] >> 2
        i += 1
        if kind == 0:
            if n >= 60:
                count = n - 59
                check(i + count <= len(buf))
                n = int.from_bytes(buf[i : i + count], "little")
                i += count
            check(i + n + 1 <= len(buf))
            out.extend(buf[i : i + n + 1])
            i += n + 1
        else:
            count = 1 << (kind - 1)
            check(i + count <= len(buf))
            offset = int.from_bytes(buf[i : i + count], "little")
            i += count
            if kind == 1:
                offset += (n >> 3) << 8
                n = 4 + (n & 7)
            else:
                n += 1
            check(0 < offset <= len(out))
            start = len(out) - offset
            pattern = out[start : start + n]
            out.extend((pattern * ((n + offset - 1) // offset))[:n])
        check(len(out) <= length)
    check(len(out) == length)
    return bytes(out)


def decompress(data: bytes) -> bytes:
    result = bytearray()
    pos = 0
    while pos < len(data):
        check(pos + 4 <= len(data) and data[pos] == 0)
        size = int.from_bytes(data[pos + 1 : pos + 4], "little")
        pos += 4
        check(pos + size <= len(data))
        result.extend(_snappy(data[pos : pos + size]))
        check(len(result) <= LIMIT)
        pos += size
    return bytes(result)


def compress(data: bytes) -> bytes:
    result = bytearray()
    for pos in range(0, len(data), 32768):
        block = data[pos : pos + 32768]
        n = len(block) - 1
        tag = bytes([n << 2]) if n < 60 else b"\xf4" + pack("<H", n)
        chunk = vint(n + 1) + tag + block
        result.extend(pack("<I", len(chunk) << 8) + chunk)
    return bytes(result)


def fields(buf: bytes) -> Iterator[tuple[int, int, bytes]]:
    i = 0
    while i < len(buf):
        key, i = read_int(buf, i)
        number, kind = key >> 3, key & 7
        check(0 < number < 2**29 and kind in (0, 1, 2, 5))
        if kind == 0:
            _, end = read_int(buf, i)
        elif kind == 2:
            n, i = read_int(buf, i)
            end = i + n
        else:
            end = i + (8 if kind == 1 else 4)
        check(end <= len(buf))
        yield number, kind, buf[i:end]
        i = end


def values(buf: bytes, key: int) -> Iterator[bytes]:
    return (v for k, _, v in fields(buf) if k == key)


def one(buf: bytes, key: int, default: bytes | None = None) -> bytes:
    found = iter(values(buf, key))
    val = next(found, default)
    if val is None or next(found, None) is not None:
        raise ValueError(f"Missing or ambiguous Keynote field {key}")
    return val


def integer(buf: bytes, key: int = 1) -> int:
    val = one(buf, key)
    n, end = read_int(val, 0)
    check(end == len(val))
    return n


def real(buf: bytes, key: int) -> float:
    val = one(buf, key)
    check(len(val) == 4)
    return float(unpack("<f", val)[0])


def field(k: int, val: bytes | float | int) -> bytes:
    if isinstance(val, int):
        return vint(k << 3) + vint(val)
    if isinstance(val, float):
        return vint(k << 3 | 5) + pack("<f", val)
    return vint(k << 3 | 2) + vint(len(val)) + val


def replace(buf: bytes, key: int, value: bytes | float | int, old: bytes | None = None) -> bytes:
    result = bytearray()
    hits = 0
    for k, kind, raw in fields(buf):
        if k == key and (old is None or old == raw):
            hits += 1
            result.extend(field(k, value))
        else:
            result.extend(vint(k << 3 | kind))
            if kind == 2:
                result.extend(vint(len(raw)))
            result.extend(raw)
    check(hits == 1, f"Expected one matching Keynote field {key}, found {hits}")
    return bytes(result)


@dataclass
class Record:
    header: bytes
    bodies: list[bytes]

    @property
    def uid(self) -> int:
        return integer(self.header)

    @property
    def kind(self) -> int:
        return integer(next(values(self.header, 2)))

    @property
    def body(self) -> bytes:
        check(len(self.bodies) == 1, "Compound record cannot be edited")
        return self.bodies[0]

    def update(self, body: bytes, info: bytes | None = None) -> None:
        original = one(self.header, 2)
        self.header = replace(self.header, 2, replace(info or original, 3, len(body)))
        self.bodies = [body]

    def encode(self) -> bytes:
        return vint(len(self.header)) + self.header + b"".join(self.bodies)


def records(data: bytes) -> list[Record]:
    buf = decompress(data)
    i = 0
    result = []
    while i < len(buf):
        n, i = read_int(buf, i)
        check(i + n <= len(buf))
        header = buf[i : i + n]
        i += n
        bodies = []
        for info in values(header, 2):
            size = integer(info, 3)
            check(i + size <= len(buf))
            bodies.append(buf[i : i + size])
            i += size
        check(bool(bodies))
        result.append(Record(header, bodies))
    return result


def encode(parts: list[Record]) -> bytes:
    return compress(b"".join(part.encode() for part in parts))
