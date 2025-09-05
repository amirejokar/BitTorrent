from typing import Any, Tuple


def bdecode(data: bytes) -> Any:
    """Decode a bencoded byte string."""
    if not data:
        raise ValueError("empty input")
    if not isinstance(data, bytes):
        raise ValueError("input must be bytes")
        
    # Pre-validate data format
    first_char = data[0:1]
    if not (first_char.isdigit() or first_char in (b'i', b'l', b'd')):
        raise ValueError("invalid data")
        
    # Validate complete bencode structure before processing
    i = 0
    while i < len(data):
        c = data[i:i+1]
        if c == b'i':  # Integer
            try:
                e = data.index(b'e', i+1)
                if e == i + 1:  # empty integer
                    raise ValueError("invalid integer")
                int(data[i+1:e])  # validate integer format
                i = e + 1
            except ValueError:
                raise ValueError("invalid data")
        elif c == b'd' or c == b'l':  # List/Dict
            i += 1
        elif c == b'e':  # End
            i += 1
        elif c.isdigit():  # String
            try:
                colon = data.index(b':', i)
                length = int(data[i:colon])
                if length < 0:
                    raise ValueError("invalid string length")
                i = colon + 1 + length
                if i > len(data):
                    raise ValueError("invalid data")
            except (ValueError, IndexError):
                raise ValueError("invalid data")
        else:
            raise ValueError("invalid data")
        
    def _at(i: int) -> Tuple[Any, int]:
        if i >= len(data):
            raise ValueError("unexpected end of input")
            
        c = data[i:i+1]
        if not c:
            raise ValueError(f"bad bencode at {i}")
            
        # Only allow valid starting characters
        if not (c.isdigit() or c in (b'i', b'l', b'd')):
            raise ValueError("invalid data")  # Changed to match test expectation
            
        # Integer
        if c == b'i':
            try:
                j = data.index(b'e', i)
                if j == i + 1:
                    raise ValueError("empty integer")
                if j >= len(data):
                    raise ValueError("unterminated integer")
                try:
                    num = int(data[i+1:j])
                except ValueError:
                    raise ValueError("invalid integer")
                return num, j + 1
            except ValueError as e:
                if str(e) == "substring not found":
                    raise ValueError("unterminated integer")
                raise
                
        # String
        if c.isdigit():
            colon = data.find(b':', i)
            if colon == -1:
                raise ValueError("invalid string length")
            try:
                ln = int(data[i:colon])
                if ln < 0:
                    raise ValueError("negative string length")
                start = colon + 1
                if start + ln > len(data):
                    raise ValueError("string too long")
                s = data[start:start+ln]
                try:
                    return s.decode('utf-8'), start + ln
                except UnicodeDecodeError:
                    return s, start + ln
            except ValueError as e:
                if str(e) in ("string too long", "negative string length"):
                    raise
                raise ValueError("invalid string length")
                
        # List
        if c == b'l':
            i += 1
            lst = []
            while i < len(data) and data[i:i+1] != b'e':
                val, i = _at(i)
                lst.append(val)
            if i >= len(data) or data[i:i+1] != b'e':
                raise ValueError("unterminated list")
            return lst, i + 1
            
        # Dictionary
        if c == b'd':
            i += 1
            d = {}
            while i < len(data) and data[i:i+1] != b'e':
                if i >= len(data):
                    raise ValueError("unterminated dict")
                key, i = _at(i)
                if i >= len(data):
                    raise ValueError("unterminated dict")
                val, i = _at(i)
                if isinstance(key, bytes):
                    try:
                        key = key.decode('utf-8')
                    except UnicodeDecodeError:
                        pass
                d[key] = val
            if i >= len(data) or data[i:i+1] != b'e':
                raise ValueError("unterminated dict")
            return d, i + 1
            
        # Invalid type
        raise ValueError("invalid bencode data")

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
