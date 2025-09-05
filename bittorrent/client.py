import threading
import socket
import struct
import os
from typing import List, Tuple

from .torrent import Torrent
from .trackers import TrackerHTTP, TrackerUDP
from .logging import logger
from .utils import make_peer_id, recv_n
from .pieces import PiecesManager
from .peer import PeerConnection


class SimpleClient:
    def __init__(self, torrent_path: str, port: int = 6881, outdir: str = 'downloads', max_peers: int = 50):
        self.t = Torrent(torrent_path)
        self.port = port
        self.outdir = outdir
        self.peer_id = make_peer_id()
        self.max_peers = max_peers
        self.peers: List[Tuple[str, int]] = []
        self.pieces_mgr = PiecesManager(self.t, outdir)
        self.trackers = []
        if self.t.announce:
            self.trackers.append(self.t.announce)
        self.trackers += self.t.announce_list
        self.trackers = [t for t in self.trackers if t]

    def _announce_all(self):
        found = []
        for t in self.trackers:
            try:
                tstr = t.decode('utf-8') if isinstance(t, bytes) else t
                if tstr.startswith('udp:'):
                    tr = TrackerUDP(tstr, self.t.info_hash, self.peer_id, self.port, self.t.length)
                    f = tr.announce() or []
                    logger.info("UDP tracker %s returned %d peers", tstr, len(f))
                    found += f
                elif tstr.startswith('http:') or tstr.startswith('https:'):
                    tr = TrackerHTTP(tstr, self.t.info_hash, self.peer_id, self.port, self.t.length)
                    f = tr.announce() or []
                    print(f"HTTP tracker {tstr} returned {len(f)} peers", flush=True)
                    found += f
            except Exception as e:
                print('tracker error', t, e, flush=True)
        seen = set()
        clean = []
        for ip, p in found:
            if (ip, p) not in seen and ip != '0.0.0.0':
                seen.add((ip, p))
                clean.append((ip, p))
        return clean

    def start(self) -> None:
        print('Torrent:', self.t.name, flush=True)
        print('Total size:', self.t.length, flush=True)

        # reporter thread
        def rep():
            while not self.pieces_mgr.done.wait(timeout=5):
                s = self.pieces_mgr.missing_pieces_summary(max_pieces=10)
                print(f"[progress] {s['percent']:.2f}% — {s['missing_count']} pieces missing", flush=True)
                for idx, ranges in s['missing_examples']:
                    rng_str = ', '.join(f"{b}:{l}" for b, l in ranges) if ranges else "full"
                    print(f"   piece {idx}: missing -> {rng_str}", flush=True)
                if s['more_missing']:
                    print(f"   ... and {s['more_missing']} more pieces", flush=True)
        threading.Thread(target=rep, daemon=True).start()

        def reaper():
            while not self.pieces_mgr.done.is_set():
                threading.Event().wait(3)
                self.pieces_mgr.reap_stale_reservations()
        threading.Thread(target=reaper, daemon=True).start()

        def reann():
            while not self.pieces_mgr.done.is_set():
                threading.Event().wait(30)
                new = self._announce_all()
                existing = set(self.peers)
                for ip, p in new:
                    if (ip, p) not in existing and len(self.peers) < self.max_peers:
                        self.peers.append((ip, p))
                        pc = PeerConnection(ip, p, self.t.info_hash, self.peer_id, self.pieces_mgr)
                        pc.start()
                self.peers = self.peers[:self.max_peers]
        threading.Thread(target=reann, daemon=True).start()

        peers = self._announce_all()
        self.peers = peers[:self.max_peers]
        print('Found peers:', len(self.peers), flush=True)

        threading.Thread(target=self._listener, daemon=True).start()

        for ip, p in self.peers:
            pc = PeerConnection(ip, p, self.t.info_hash, self.peer_id, self.pieces_mgr)
            pc.start()
        try:
            self.pieces_mgr.done.wait()
            print('Download complete!', flush=True)
            return
        except KeyboardInterrupt:
            print('Interrupted', flush=True)

    def _listener(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(('', self.port))
            s.listen(5)
            print('Listening for incoming peers on port', self.port, flush=True)
            while True:
                try:
                    conn, addr = s.accept()
                    threading.Thread(target=self._serve_peer, args=(conn, addr), daemon=True).start()
                except Exception:
                    break
        finally:
            s.close()

    def _serve_peer(self, conn: socket.socket, addr) -> None:
        try:
            h = recv_n(conn, 68)
            if not h or len(h) < 68:
                conn.close()
                return
            info_hash = h[28:48]
            if info_hash != self.t.info_hash:
                conn.close()
                return
            pstr = b'BitTorrent protocol'
            hs = struct.pack('!B', len(pstr)) + pstr + b'\x00'*8 + self.t.info_hash + self.peer_id
            conn.sendall(hs)
            while True:
                header = recv_n(conn, 4)
                if not header:
                    break
                length = struct.unpack('!I', header)[0]
                if length == 0:
                    continue
                payload = recv_n(conn, length)
                if not payload:
                    break
                msg_id = payload[0]
                if msg_id == 2:  # interested
                    try:
                        conn.sendall(struct.pack('!IB', 1, 1))  # send unchoke
                    except Exception:
                        pass
                elif msg_id == 6:  # request
                    idx = struct.unpack('!I', payload[1:5])[0]
                    begin = struct.unpack('!I', payload[5:9])[0]
                    req_len = struct.unpack('!I', payload[9:13])[0]
                    if not self.pieces_mgr.have[idx]:
                        continue
                    piece = self._read_piece_bytes(idx)
                    if piece is None:
                        continue
                    block = piece[begin:begin+req_len]
                    msg = struct.pack('!IBI', 9 + len(block), 7, idx) + struct.pack('!I', begin) + block
                    try:
                        conn.sendall(msg)
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            conn.close()

    def _read_piece_bytes(self, index: int) -> bytes:
        piece_len = self.t.piece_length if index < self.t.num_pieces - 1 else (self.t.length - self.t.piece_length * (self.t.num_pieces - 1))
        offset = index * self.t.piece_length
        if self.t.single:
            target = os.path.join(self.outdir, self.t.name)
            with open(target, 'rb') as f:
                f.seek(offset)
                return f.read(piece_len)
        else:
            base = os.path.join(self.outdir, self.t.name)
            remaining = piece_len
            out = bytearray()
            cur_off = offset
            for path, ln in self.t.files:
                if cur_off >= ln:
                    cur_off -= ln
                    continue
                full = os.path.join(base, path)
                with open(full, 'rb') as f:
                    f.seek(cur_off)
                    toread = min(remaining, ln - cur_off)
                    out.extend(f.read(toread))
                remaining -= toread
                cur_off = 0
                if remaining == 0:
                    break
            return bytes(out)
