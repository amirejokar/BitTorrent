#!/usr/bin/env python3
"""
Aggressive CLI BitTorrent client (educational).
Keeps features:
 - read .torrent
 - http + udp trackers (compact)
 - parse BITFIELD/HAVE and track which peers have which pieces
 - allow multiple outstanding requests per peer
 - reservation timestamps with timeout + reap stale
 - periodic reannounce
 - reporter thread prints progress
 - listens for incoming peers & serves requests for pieces we have
Usage:
    python cli_bittorrent_client_complete.py <file.torrent> --port 6881 --outdir ./downloads
"""
import argparse
import os
import random
import socket
import struct
import hashlib
import threading
import time
import sys
import urllib.parse
import urllib.request

# ----------------------------- minimal bencode -----------------------------
def bdecode(data: bytes):
    def _at(i):
        c = data[i:i+1]
        if c == b'i':
            j = data.index(b'e', i)
            num = int(data[i+1:j])
            return num, j+1
        if c == b'l':
            i += 1
            lst = []
            while data[i:i+1] != b'e':
                val, i = _at(i)
                lst.append(val)
            return lst, i+1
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
            return d, i+1
        if c and c.isdigit():
            colon = data.index(b':', i)
            ln = int(data[i:colon])
            start = colon + 1
            s = data[start:start+ln]
            return s, start+ln
        raise ValueError('bad bencode at %d' % i)
    val, _ = _at(0)
    return val

def bencode(x):
    if isinstance(x, int):
        return b'i' + str(x).encode() + b'e'
    if isinstance(x, bytes):
        return str(len(x)).encode() + b':' + x
    if isinstance(x, str):
        return bencode(x.encode())
    if isinstance(x, list):
        return b'l' + b''.join(bencode(i) for i in x) + b'e'
    if isinstance(x, dict):
        items = sorted(((k.encode() if isinstance(k,str) else k), v) for k,v in x.items())
        out = b'd'
        for k,v in items:
            out += bencode(k)
            out += bencode(v)
        out += b'e'
        return out
    raise TypeError('unsupported type')

# ----------------------------- torrent metadata -----------------------------
class Torrent:
    def __init__(self, path):
        raw = open(path, 'rb').read()
        meta = bdecode(raw)
        if not isinstance(meta, dict):
            raise ValueError('invalid torrent')
        self.meta = meta
        self.announce = meta.get('announce')
        self.announce_list = meta.get('announce-list', [])
        # flatten announce-list
        flat = []
        if isinstance(self.announce_list, list):
            for a in self.announce_list:
                if isinstance(a, list):
                    for b in a:
                        flat.append(b)
                else:
                    flat.append(a)
        self.announce_list = flat
        self.info = meta.get('info')
        info_b = bencode(self.info)
        self.info_hash = hashlib.sha1(info_b).digest()
        self.piece_length = self.info.get('piece length')
        pieces = self.info.get('pieces')
        if isinstance(pieces, str):
            pieces = pieces.encode('latin1')
        self.pieces_raw = pieces
        self.num_pieces = len(pieces) // 20
        self.piece_hashes = [pieces[i*20:(i+1)*20] for i in range(self.num_pieces)]
        name = self.info.get('name')
        self.name = name.decode('utf-8') if isinstance(name, bytes) else name
        if 'length' in self.info:
            self.single = True
            self.length = self.info.get('length')
            self.files = [(self.name, self.length)]
        else:
            self.single = False
            files = self.info.get('files')
            self.files = []
            total = 0
            for f in files:
                ln = f.get('length')
                path_elems = [p.decode('utf-8') if isinstance(p, bytes) else p for p in f.get('path')]
                path = os.path.join(*path_elems)
                self.files.append((path, ln))
                total += ln
            self.length = total

# ----------------------------- tracker clients -----------------------------
def parse_compact_peers(peers_bin: bytes):
    peers = []
    # compact IPv4 6-byte chunks
    if not peers_bin:
        return peers
    # sometimes trackers return binary or list(dict). handle binary compact.
    if isinstance(peers_bin, bytes):
        for i in range(0, len(peers_bin), 6):
            chunk = peers_bin[i:i+6]
            if len(chunk) < 6:
                break
            ip = socket.inet_ntoa(chunk[0:4])
            port = struct.unpack('!H', chunk[4:6])[0]
            peers.append((ip, port))
    return peers

class TrackerHTTP:
    def __init__(self, url, info_hash, peer_id, port, left):
        self.url = url.decode('utf-8') if isinstance(url, bytes) else url
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.port = port
        self.left = left

    def announce(self):
        params = {
            'info_hash': self.info_hash,
            'peer_id': self.peer_id,
            'port': str(self.port).encode('utf-8'),
            'uploaded': b'0',
            'downloaded': b'0',
            'left': str(self.left).encode('utf-8'),
            'compact': b'1',
            'event': b'started'
        }
        q = []
        for k,v in params.items():
            if isinstance(v, bytes):
                val = urllib.parse.quote_from_bytes(v)
            else:
                val = urllib.parse.quote(str(v))
            q.append(f"{k}={val}")
        qs = '&'.join(q)
        url = self.url + ('&' if '?' in self.url else '?') + qs
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = resp.read()
                d = bdecode(data)
                peers = d.get('peers')
                if isinstance(peers, bytes):
                    peers = parse_compact_peers(peers)
                return peers if peers else []
        except Exception as e:
            print('HTTP tracker error', e, flush=True)
            return []

class TrackerUDP:
    UDP_PROTOCOL_ID = 0x41727101980  # as in spec
    def __init__(self, url, info_hash, peer_id, port, left):
        self.url = url.decode('utf-8') if isinstance(url, bytes) else url
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.port = port
        self.left = left
        p = urllib.parse.urlparse(self.url)
        self.host = p.hostname
        self.portnum = p.port or 80

    def announce(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(5)
        try:
            tx = random.getrandbits(32)
            pkt = struct.pack('!QII', TrackerUDP.UDP_PROTOCOL_ID, 0, tx)
            s.sendto(pkt, (self.host, self.portnum))
            data, _ = s.recvfrom(1024)
            if len(data) < 16:
                print('udp handshake short', flush=True)
                return []
            action, rtx = struct.unpack('!II', data[:8])
            if action != 0 or rtx != tx:
                print('udp handshake mismatch', flush=True)
                return []
            conn_id = struct.unpack('!Q', data[8:16])[0]
            tx = random.getrandbits(32)
            downloaded = 0
            left = self.left
            uploaded = 0
            event = 2  # started
            ip = 0
            key = random.getrandbits(32)
            num_want = -1
            port = self.port
            payload = struct.pack('!QII20s20sQQQIIIiH',
                                  conn_id,
                                  1,
                                  tx,
                                  self.info_hash,
                                  self.peer_id,
                                  downloaded,
                                  left,
                                  uploaded,
                                  event,
                                  ip,
                                  key,
                                  num_want,
                                  port)
            s.sendto(payload, (self.host, self.portnum))
            data, _ = s.recvfrom(4096)
            if len(data) < 20:
                print('udp announce short', flush=True)
                return []
            action, rtx, interval, leechers, seeders = struct.unpack('!IIIII', data[:20])
            peers_bin = data[20:]
            peers = parse_compact_peers(peers_bin)
            return peers
        except Exception as e:
            print('udp tracker error', e, flush=True)
            return []
        finally:
            s.close()

# ----------------------------- helpers -----------------------------
def make_peer_id():
    return b'-PC0001-' + ''.join(random.choice('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(12)).encode('utf-8')

def bitfield_bytes_to_set(bts, num_pieces):
    have = set()
    for i in range(num_pieces):
        byte_idx = i // 8
        bit_idx = 7 - (i % 8)
        if byte_idx < len(bts) and (bts[byte_idx] & (1 << bit_idx)):
            have.add(i)
    return have

# ----------------------------- wire protocol constants -----------------------------
MSG_CHOKE = 0
MSG_UNCHOKE = 1
MSG_INTERESTED = 2
MSG_NOT_INTERESTED = 3
MSG_HAVE = 4
MSG_BITFIELD = 5
MSG_REQUEST = 6
MSG_PIECE = 7
MSG_CANCEL = 8

def recv_n(sock, n):
    data = b''
    try:
        while len(data) < n:
            more = sock.recv(n - len(data))
            if not more:
                return None
            data += more
    except socket.timeout:
        return None
    except Exception:
        return None
    return data

# ----------------------------- pieces manager -----------------------------
class PiecesManager:
    RESERVATION_TIMEOUT = 10.0
    def __init__(self, torrent: Torrent, outdir: str):
        self.t = torrent
        self.outdir = outdir
        self.piece_length = torrent.piece_length
        self.num_pieces = torrent.num_pieces
        self.total_len = torrent.length
        self.have = [False]*self.num_pieces
        self.buffers = []
        self.got_maps = []
        self.requested_maps = []  # per-piece list of reservation timestamps
        self.received_counts = [0]*self.num_pieces
        self.lock = threading.Lock()
        self.done = threading.Event()
        # which peers claim which piece
        self.piece_peers = [set() for _ in range(self.num_pieces)]
        self._prepare_files()
        for i in range(self.num_pieces):
            plen = self.piece_length if i < self.num_pieces-1 else (self.total_len - self.piece_length*(self.num_pieces-1))
            self.buffers.append(bytearray(plen))
            self.got_maps.append(bytearray(plen))
            self.requested_maps.append([0.0]*plen)

    def _prepare_files(self):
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

    def add_block(self, index, begin, block):
        with self.lock:
            if self.have[index]:
                return 0
            buf = self.buffers[index]
            got = self.got_maps[index]
            req = self.requested_maps[index]
            piece_len = len(buf)
            if begin >= piece_len:
                return 0
            end = min(begin + len(block), piece_len)
            newly = 0
            buf[begin:end] = block[:end-begin]
            for i in range(begin, end):
                if got[i] == 0:
                    got[i] = 1
                    newly += 1
                if i < len(req) and req[i] != 0.0:
                    req[i] = 0.0
            if newly:
                self.received_counts[index] += newly
            # full piece?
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
                    self.requested_maps[index] = [0.0]*piece_len
                    self.received_counts[index] = 0
                    if self.done.is_set():
                        self.done.clear()
                    return 0
            return newly

    def _write_piece(self, index, data: bytes):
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
                    f.write(data[pos:pos+write_here])
                remaining -= write_here
                pos += write_here
                cur_off = 0
                if remaining == 0:
                    break

    def next_request_and_reserve(self, prefer_peer=None):
        now = time.time()
        block_size = 16384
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
                piece_len = self.piece_length if i < self.num_pieces-1 else (self.total_len - self.piece_length*(self.num_pieces-1))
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
                for k in range(begin, begin+length):
                    req[k] = now
                return (i, begin, length)
            return None

    def peer_has_piece(self, index, peer_key):
        with self.lock:
            if 0 <= index < self.num_pieces:
                self.piece_peers[index].add(peer_key)

    def add_peer_bitfield(self, peer_key, have_set):
        with self.lock:
            for idx in have_set:
                if 0 <= idx < self.num_pieces:
                    self.piece_peers[idx].add(peer_key)

    def remove_peer(self, peer_key):
        with self.lock:
            for s in self.piece_peers:
                s.discard(peer_key)

    def reap_stale_reservations(self, timeout=None):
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

    def missing_ranges_for_piece(self, index):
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
                    ranges.append((start, i-start))
                else:
                    i += 1
            return ranges

    def missing_pieces_summary(self, max_pieces=20):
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

    def complete(self):
        with self.lock:
            return all(self.have)

# ----------------------------- peer connection -----------------------------
class PeerConnection(threading.Thread):
    def __init__(self, ip, port, info_hash, peer_id, pieces_mgr, am_choking=False, max_outstanding=5):
        super().__init__(daemon=True)
        self.ip = ip
        self.port = port
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.sock = None
        self.alive = True
        self.pieces_mgr = pieces_mgr
        self.peer_choking = True
        self.am_choking = am_choking
        self.request_thread = None
        self.duplicate_count = 0
        self.outstanding = set()
        self.max_outstanding = max_outstanding

    def run(self):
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
                            print(f"too many duplicate blocks from {self.ip}, closing", flush=True)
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

    def _clear_outstanding(self, index, begin, length):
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

    def request_loop(self):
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
                self.sock.sendall(msg)
            except Exception:
                break
            time.sleep(0.01)

# ----------------------------- main client -----------------------------
class SimpleClient:
    def __init__(self, torrent_path, port=6881, outdir='downloads', max_peers=50):
        self.t = Torrent(torrent_path)
        self.port = port
        self.outdir = outdir
        self.peer_id = make_peer_id()
        self.max_peers = max_peers
        self.peers = []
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
                    print(f"UDP tracker {tstr} returned {len(f)} peers", flush=True)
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

    def start(self):
        print('Torrent:', self.t.name, flush=True)
        print('Total size:', self.t.length, flush=True)
        # reporter
        def rep():
            while not self.pieces_mgr.done.wait(timeout=5):
                s = self.pieces_mgr.missing_pieces_summary(max_pieces=10)
                print(f"[progress] {s['percent']:.2f}% — {s['missing_count']} pieces missing", flush=True)
                for idx, ranges in s['missing_examples']:
                    rng_str = ', '.join(f"{b}:{l}" for b,l in ranges) if ranges else "full"
                    print(f"   piece {idx}: missing -> {rng_str}", flush=True)
                if s['more_missing']:
                    print(f"   ... and {s['more_missing']} more pieces", flush=True)
        threading.Thread(target=rep, daemon=True).start()

        # reap stale reservations
        def reaper():
            while not self.pieces_mgr.done.is_set():
                time.sleep(3)
                self.pieces_mgr.reap_stale_reservations()
        threading.Thread(target=reaper, daemon=True).start()

        # reannouncer
        def reann():
            while not self.pieces_mgr.done.is_set():
                time.sleep(30)
                new = self._announce_all()
                existing = set(self.peers)
                for ip, p in new:
                    if (ip, p) not in existing and len(self.peers) < self.max_peers:
                        self.peers.append((ip, p))
                        pc = PeerConnection(ip, p, self.t.info_hash, self.peer_id, self.pieces_mgr)
                        pc.start()
                self.peers = self.peers[:self.max_peers]
        threading.Thread(target=reann, daemon=True).start()

        # initial announce
        peers = self._announce_all()
        self.peers = peers[:self.max_peers]
        print('Found peers:', len(self.peers), flush=True)
        # start listener
        threading.Thread(target=self._listener, daemon=True).start()
        # connect to peers
        for ip, p in self.peers:
            pc = PeerConnection(ip, p, self.t.info_hash, self.peer_id, self.pieces_mgr)
            pc.start()
        try:
            self.pieces_mgr.done.wait()
            print('Download complete!', flush=True)
            return
        except KeyboardInterrupt:
            print('Interrupted', flush=True)

    def _listener(self):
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

    def _serve_peer(self, conn, addr):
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
                if msg_id == MSG_INTERESTED:
                    try:
                        conn.sendall(struct.pack('!IB', 1, MSG_UNCHOKE))
                    except Exception:
                        pass
                elif msg_id == MSG_REQUEST:
                    idx = struct.unpack('!I', payload[1:5])[0]
                    begin = struct.unpack('!I', payload[5:9])[0]
                    req_len = struct.unpack('!I', payload[9:13])[0]
                    if not self.pieces_mgr.have[idx]:
                        continue
                    piece = self._read_piece_bytes(idx)
                    if piece is None:
                        continue
                    block = piece[begin:begin+req_len]
                    msg = struct.pack('!IBI', 9 + len(block), MSG_PIECE, idx) + struct.pack('!I', begin) + block
                    try:
                        conn.sendall(msg)
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            conn.close()

    def _read_piece_bytes(self, index):
        piece_len = self.t.piece_length if index < self.t.num_pieces-1 else (self.t.length - self.t.piece_length*(self.t.num_pieces-1))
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

# ----------------------------- cli -----------------------------
def main():
    p = argparse.ArgumentParser(description='Simple CLI BitTorrent client (educational)')
    p.add_argument('torrent', help='path to .torrent file')
    p.add_argument('--port', type=int, default=6881, help='listening port')
    p.add_argument('--outdir', default='downloads', help='output folder')
    p.add_argument('--max-peers', type=int, default=50, help='max peers to connect')
    args = p.parse_args()
    client = SimpleClient(args.torrent, port=args.port, outdir=args.outdir, max_peers=args.max_peers)
    client.start()

if __name__ == '__main__':
    main()
