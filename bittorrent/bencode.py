from typing import Any, Tuple


def bdecode(data: bytes) -> Any:
    def _at(i: int) -> Tuple[Any, int]:
        c = data[i:i+1]
        if not c:
            raise ValueError(f"bad bencode at {i}")
        if c == b'i':
            j = data.index(b'e', i)
            num = int(data[i+1:j])
            return num, j + 1
        if c == b'l':
            i += 1
            lst = []
            while data[i:i+1] != b'e':
                val, i = _at(i)
                lst.append(val)
            return lst, i + 1
        if c == b'd':
            i += 1
            d = {}
            while data[i:i+1] != b'e':
                key, i = _at(i)
                val, i = _at(i)
                if isinstance(key, bytes):
                    d[key.decode('utf-8')] = val
                else:
                    d[str(key)] = val
            return d, i + 1
        if c.isdigit():
            colon = data.index(b':', i)
            ln = int(data[i:colon])
            start = colon + 1
            s = data[start:start+ln]
            return s, start + ln
        raise ValueError(f'bad bencode at {i}')

    val, _ = _at(0)
    return val


def bencode(x: Any) -> bytes:
    """Encode a Python object into bencoded bytes (supports int, bytes, str, list, dict)."""
    if isinstance(x, int):
        return b'i' + str(x).encode() + b'e'
    if isinstance(x, bytes):
        return str(len(x)).encode() + b':' + x
    if isinstance(x, str):
        return bencode(x.encode())
    if isinstance(x, list):
        return b'l' + b''.join(bencode(i) for i in x) + b'e'
    if isinstance(x, dict):
        items = sorted(((k.encode() if isinstance(k, str) else k), v) for k, v in x.items())
        out = b'd'
        for k, v in items:
            out += bencode(k)
            out += bencode(v)
        out += b'e'
        return out
    raise TypeError('unsupported type for bencode')
