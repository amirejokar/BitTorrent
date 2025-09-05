import socket
import struct
import random
import urllib.parse
import urllib.request
from typing import List, Tuple, Optional, Any

from .bencode import bdecode
from .retry import with_retry


def parse_compact_peers(peers_bin: bytes) -> List[Tuple[str, int]]:
    peers: List[Tuple[str, int]] = []
    if not peers_bin:
        return peers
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
    def __init__(self, url: str, info_hash: bytes, peer_id: bytes, port: int, left: int):
        self.url = url
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.port = port
        self.left = left

    @with_retry(max_attempts=3, initial_delay=2.0)
    def announce(self) -> List[Tuple[str, int]]:
        """Announce to HTTP tracker with retry logic.
        
        Returns:
            List of peer (ip, port) tuples
        
        Raises:
            Exception: If all retry attempts fail
        """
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
        for k, v in params.items():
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
    UDP_PROTOCOL_ID = 0x41727101980

    def __init__(self, url: str, info_hash: bytes, peer_id: bytes, port: int, left: int):
        self.url = url
        self.info_hash = info_hash
        self.peer_id = peer_id
        self.port = port
        self.left = left
        p = urllib.parse.urlparse(self.url)
        self.host = p.hostname
        self.portnum = p.port or 80

    def announce(self) -> List[Tuple[str, int]]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(5)
        try:
            tx = random.getrandbits(32)
            pkt = struct.pack('!QII', TrackerUDP.UDP_PROTOCOL_ID, 0, tx)
            s.sendto(pkt, (self.host, self.portnum))
            data, _ = s.recvfrom(1024)
            if len(data) < 16:
                print('udp handshake shoro shod', flush=True)
                return []
            action, rtx = struct.unpack('!II', data[:8])
            if action != 0 or rtx != tx:
                print('udp handshake mismatch !!', flush=True)
                return []
            conn_id = struct.unpack('!Q', data[8:16])[0]
            tx = random.getrandbits(32)
            downloaded = 0
            left = self.left
            uploaded = 0
            event = 2  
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
