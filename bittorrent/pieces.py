import os
import threading
import time
import hashlib
from typing import List, Tuple, Optional

from .torrent import Torrent


class PiecesManager:
    RESERVATION_TIMEOUT = 10.0
    BLOCK_SIZE = 16384

    def __init__(self, torrent: Torrent, outdir: str):
        """Initialize PiecesManager.
        
        Args:
            torrent: Torrent metadata
            outdir: Output directory for downloaded files
        """
        self.t = torrent
        self.outdir = outdir
        self.piece_length = torrent.piece_length
        self.num_pieces = torrent.num_pieces
        self.total_len = torrent.length
        self.have = [False] * self.num_pieces
        self.buffers: List[bytearray] = []
        self.got_maps: List[bytearray] = []
        self.requested_maps: List[List[float]] = []  
        self.received_counts = [0] * self.num_pieces
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.piece_peers: List[set] = [set() for _ in range(self.num_pieces)]
        self._prepare_files()
        for i in range(self.num_pieces):
            plen = self.piece_length if i < self.num_pieces - 1 else (self.total_len - self.piece_length * (self.num_pieces - 1))
            self.buffers.append(bytearray(plen))
            self.got_maps.append(bytearray(plen))
            self.requested_maps.append([0.0] * plen)

    def _prepare_files(self) -> None:
        base = os.path.join(self.outdir, self.t.name)
        if self.t.single:
            os.makedirs(self.outdir, exist_ok=True)
            fpath = base
            d = os.path.dirname(fpath)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(fpath, 'wb') as f:
                f.truncate(self.t.length)
        else:
            for path, ln in self.t.files:
                full = os.path.join(self.outdir, self.t.name, path)
                d = os.path.dirname(full)
                if d:
                    os.makedirs(d, exist_ok=True)
                with open(full, 'wb') as f:
                    f.truncate(ln)

    def add_block(self, index: int, begin: int, block: bytes) -> int:
        """Add a block to a piece and validate if complete.
        
        Args:
            index: Piece index
            begin: Offset within piece
            block: Block data
            
        Returns:
            Number of new bytes added
        """
        with self.lock:
            # Skip if we already have this piece
            if self.have[index]:
                return 0
                
            buf = self.buffers[index]
            got = self.got_maps[index]
            req = self.requested_maps[index]
            piece_len = len(buf)
            
            # Validate input
            if begin >= piece_len:
                return 0
            if begin + len(block) > piece_len:
                return 0
                
            # Add the block
            end = begin + len(block)
            newly = 0
            buf[begin:end] = block
            
            # Update maps
            for i in range(begin, end):
                if got[i] == 0:
                    got[i] = 1
                    newly += 1
                if i < len(req):
                    req[i] = 0.0  # Clear reservation
                    
            # Update received count
            if newly:
                self.received_counts[index] += newly
            # full piec
            if self.received_counts[index] >= piece_len:
                sha = hashlib.sha1(bytes(buf)).digest()
                if sha == self.t.piece_hashes[index]:
                    print('Piece', index, 'verified', flush=True)
                    self._write_piece(index, bytes(buf))
                    self.have[index] = True
                    # free memory
                    self.buffers[index] = bytearray()
                    self.got_maps[index] = bytearray()
                    self.requested_maps[index] = []
                    if all(self.have):
                        self.done.set()
                else:
                    print('Piece', index, 'hash mismatch — reset', flush=True)
                    # reset
                    self.buffers[index] = bytearray(piece_len)
                    self.got_maps[index] = bytearray(piece_len)
                    self.requested_maps[index] = [0.0] * piece_len
                    self.received_counts[index] = 0
                    if self.done.is_set():
                        self.done.clear()
                    return 0
            return newly

    def _write_piece(self, index: int, data: bytes) -> None:
        offset = index * self.piece_length
        if self.t.single:
            target = os.path.join(self.outdir, self.t.name)
            with open(target, 'r+b') as f:
                f.seek(offset)
                f.write(data)
        else:
            base = os.path.join(self.outdir, self.t.name)
            remaining = len(data)
            pos = 0
            cur_off = offset
            for path, ln in self.t.files:
                if cur_off >= ln:
                    cur_off -= ln
                    continue
                full = os.path.join(base, path)
                write_here = min(remaining, ln - cur_off)
                with open(full, 'r+b') as f:
                    f.seek(cur_off)
                    f.write(data[pos:pos + write_here])
                remaining -= write_here
                pos += write_here
                cur_off = 0
                if remaining == 0:
                    break

    def next_request_and_reserve(self, prefer_peer: tuple = None) -> Optional[Tuple[int, int, int]]:
        now = time.time()
        block_size = PiecesManager.BLOCK_SIZE
        with self.lock:
            inds = range(self.num_pieces)
            if prefer_peer:
                pref = [i for i in inds if prefer_peer in self.piece_peers[i] and not self.have[i]]
                order = pref + [i for i in inds if i not in pref]
            else:
                order = inds
            for i in order:
                if self.have[i]:
                    continue
                piece_len = self.piece_length if i < self.num_pieces - 1 else (self.total_len - self.piece_length * (self.num_pieces - 1))
                got = self.got_maps[i]
                req = self.requested_maps[i]
                begin = None
                for j in range(piece_len):
                    if got[j] == 0 and (req[j] == 0.0 or (now - req[j]) > self.RESERVATION_TIMEOUT):
                        begin = j
                        break
                if begin is None:
                    continue
                length = min(block_size, piece_len - begin)
                for k in range(begin, begin + length):
                    req[k] = now
                return (i, begin, length)
            return None

    def peer_has_piece(self, index: int, peer_key: tuple) -> None:
        with self.lock:
            if 0 <= index < self.num_pieces:
                self.piece_peers[index].add(peer_key)

    def add_peer_bitfield(self, peer_key: tuple, have_set: set) -> None:
        with self.lock:
            for idx in have_set:
                if 0 <= idx < self.num_pieces:
                    self.piece_peers[idx].add(peer_key)

    def remove_peer(self, peer_key: tuple) -> None:
        with self.lock:
            for s in self.piece_peers:
                s.discard(peer_key)

    def reap_stale_reservations(self, timeout: float = None) -> None:
        if timeout is None:
            timeout = self.RESERVATION_TIMEOUT
        now = time.time()
        with self.lock:
            for i in range(self.num_pieces):
                if self.have[i]:
                    continue
                req = self.requested_maps[i]
                for j in range(len(req)):
                    if req[j] != 0.0 and (now - req[j]) > timeout:
                        req[j] = 0.0

    def missing_ranges_for_piece(self, index: int):
        with self.lock:
            if self.have[index]:
                return []
            got = self.got_maps[index]
            ln = len(got)
            ranges = []
            i = 0
            while i < ln:
                if got[i] == 0:
                    start = i
                    while i < ln and got[i] == 0:
                        i += 1
                    ranges.append((start, i - start))
                else:
                    i += 1
            return ranges

    def missing_pieces_summary(self, max_pieces: int = 20):
        with self.lock:
            total_rcvd = sum(self.received_counts)
            percent = (total_rcvd / self.total_len) * 100 if self.total_len else 0.0
            missing = [i for i, h in enumerate(self.have) if not h]
        details = []
        for i in missing[:max_pieces]:
            ranges = self.missing_ranges_for_piece(i)
            details.append((i, ranges[:2]))
        more = max(0, len(missing) - max_pieces)
        return {
            'total_received': total_rcvd,
            'total_length': self.total_len,
            'percent': percent,
            'missing_count': len(missing),
            'missing_examples': details,
            'more_missing': more
        }

    def list_missing_piece_indices(self):
        with self.lock:
            return [i for i, h in enumerate(self.have) if not h]

    def complete(self) -> bool:
        """Check if download is complete.
        
        Returns:
            True if all pieces have been downloaded and verified
        """
        with self.lock:
            return all(self.have)

    def cleanup(self) -> None:
        """Clean up resources used by PiecesManager."""
        with self.lock:
            # Clear buffers to free memory
            self.buffers = []
            self.got_maps = []
            self.requested_maps = []
            # Clear other data structures
            self.piece_peers = []
            self.received_counts = []
            
    def __del__(self) -> None:
        """Ensure resources are cleaned up."""
        self.cleanup()
