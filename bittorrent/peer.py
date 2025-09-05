
import socket
import struct
import threading
import time
from typing import Tuple, Optional

from .utils import recv_n
from .utils import bitfield_bytes_to_set
from .pieces import PiecesManager
from .ratelimit import RateLimiter

# Default rate limits (50 KB/s)
DEFAULT_DOWNLOAD_RATE = 50 * 1024
DEFAULT_UPLOAD_RATE = 50 * 1024

MSG_CHOKE = 0
MSG_UNCHOKE = 1
MSG_INTERESTED = 2
MSG_NOT_INTERESTED = 3
MSG_HAVE = 4
MSG_BITFIELD = 5
MSG_REQUEST = 6
MSG_PIECE = 7
MSG_CANCEL = 8


class PeerConnection(threading.Thread):
    def __init__(self, ip: str, port: int, info_hash: bytes, peer_id: bytes, pieces_mgr: PiecesManager, am_choking: bool = False, max_outstanding: int = 5):
        super().__init__(daemon=True)
        self.ip = ip
        self.port = port
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.sock: Optional[socket.socket] = None
        self.alive = True
        self.pieces_mgr = pieces_mgr
        self.peer_choking = True
        self.am_choking = am_choking
        self.request_thread: Optional[threading.Thread] = None
        self.duplicate_count = 0
        self.outstanding = set()
        self.max_outstanding = max_outstanding
        
        # Rate limiters for upload and download
        self.download_limiter = RateLimiter(DEFAULT_DOWNLOAD_RATE)
        self.upload_limiter = RateLimiter(DEFAULT_UPLOAD_RATE)

    def run(self) -> None:
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(10)
            self.sock.connect((self.ip, self.port))
            self.sock.settimeout(5)
            pstr = b'BitTorrent protocol'
            hs = struct.pack('!B', len(pstr)) + pstr + b'\x00'*8 + self.info_hash + self.peer_id
            self.sock.sendall(hs)
            resp = recv_n(self.sock, 68)
            if not resp or len(resp) < 68:
                print('handshake failed from', self.ip, flush=True)
                return
            if resp[28:48] != self.info_hash:
                print('info_hash mismatch from', self.ip, flush=True)
                return
            # send interested
            try:
                self.sock.sendall(struct.pack('!IB', 1, MSG_INTERESTED))
            except Exception:
                pass
            while self.alive and not self.pieces_mgr.complete():
                header = recv_n(self.sock, 4)
                if not header:
                    break
                length = struct.unpack('!I', header)[0]
                if length == 0:
                    continue
                payload = recv_n(self.sock, length)
                if not payload:
                    break
                msg_id = payload[0]
                if msg_id == MSG_UNCHOKE:
                    self.peer_choking = False
                    if not self.request_thread or not self.request_thread.is_alive():
                        self.request_thread = threading.Thread(target=self.request_loop, daemon=True)
                        self.request_thread.start()
                elif msg_id == MSG_CHOKE:
                    self.peer_choking = True
                elif msg_id == MSG_HAVE:
                    idx = struct.unpack('!I', payload[1:5])[0]
                    self.pieces_mgr.peer_has_piece(idx, (self.ip, self.port))
                elif msg_id == MSG_BITFIELD:
                    bf = payload[1:]
                    have_set = bitfield_bytes_to_set(bf, self.pieces_mgr.num_pieces)
                    self.pieces_mgr.add_peer_bitfield((self.ip, self.port), have_set)
                elif msg_id == MSG_PIECE:
                    idx = struct.unpack('!I', payload[1:5])[0]
                    begin = struct.unpack('!I', payload[5:9])[0]
                    block = payload[9:]
                    newly = self.pieces_mgr.add_block(idx, begin, block)
                    if newly == 0:
                        self.duplicate_count += 1
                        if self.duplicate_count > 16:
                            print(f"too many duplicate blocks from {self.ip}, closing =>", flush=True)
                            break
                    else:
                        self.duplicate_count = 0
                    self._clear_outstanding(idx, begin, len(block))
                # other messages ignored
        except Exception:
            pass
        finally:
            try:
                self.pieces_mgr.remove_peer((self.ip, self.port))
            except Exception:
                pass
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass

    def _clear_outstanding(self, index: int, begin: int, length: int) -> None:
        to_rm = set()
        for req in list(self.outstanding):
            if req[0] == index:
                rbegin = req[1]
                rlen = req[2]
                rend = rbegin + rlen
                if not (begin + length <= rbegin or begin >= rend):
                    to_rm.add(req)
        for r in to_rm:
            try:
                self.outstanding.remove(r)
            except KeyError:
                pass

    def request_loop(self) -> None:
        while not self.pieces_mgr.complete() and self.alive:
            if self.peer_choking:
                time.sleep(0.5)
                continue
            if len(self.outstanding) >= self.max_outstanding:
                time.sleep(0.01)
                continue
            want = self.pieces_mgr.next_request_and_reserve(prefer_peer=(self.ip, self.port))
            if not want:
                time.sleep(0.2)
                continue
            index, begin, length = want
            self.outstanding.add((index, begin, length))
            msg = struct.pack('!IBIII', 13, MSG_REQUEST, index, begin, length)
            try:
                if self.sock:
                    self.sock.sendall(msg)
            except Exception:
                break
            time.sleep(0.01)
