import random
import socket
from typing import Optional


#32 bit tasadofi
def make_peer_id() -> bytes:
    return b'-PC0001-' + ''.join(random.choice('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(12)).encode('utf-8')


def recv_n(sock: socket.socket, n: int, timeout: Optional[float] = None) -> Optional[bytes]:
    """Receive exactly n bytes or return None on timeout/EOF."""
    data = b''
    try:
        if timeout is not None:
            sock.settimeout(timeout)
        while len(data) < n:
            more = sock.recv(n - len(data))
            if not more:
                return None
            data += more
    except Exception:
        return None
    return data


def bitfield_bytes_to_set(bts: bytes, num_pieces: int):
    have = set()
    for i in range(num_pieces):
        byte_idx = i // 8
        bit_idx = 7 - (i % 8)
        if byte_idx < len(bts) and (bts[byte_idx] & (1 << bit_idx)):
            have.add(i)
    return have
