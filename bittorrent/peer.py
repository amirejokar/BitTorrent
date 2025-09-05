
import socket
import struct
import threading
import time
from typing import Tuple, Optional

from .utils import recv_n
from .utils import bitfield_bytes_to_set
from .pieces import PiecesManager
from .ratelimit import RateLimiter

# Message type constants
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
    # Class constants
    DEFAULT_DOWNLOAD_RATE = 50 * 1024  # 50 KB/s
    DEFAULT_UPLOAD_RATE = 50 * 1024    # 50 KB/s
    PROTOCOL_STRING = b'BitTorrent protocol'
    HANDSHAKE_LENGTH = 68
    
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
        self.peer_interested = False
        self.am_interested = False
        self.request_thread: Optional[threading.Thread] = None
        self.duplicate_count = 0
        self.outstanding = set()
        self.max_outstanding = max_outstanding
        
        # Thread safety
        self.lock = threading.Lock()
        
        # Rate limiters
        self.download_limiter = RateLimiter(self.DEFAULT_DOWNLOAD_RATE)
        self.upload_limiter = RateLimiter(self.DEFAULT_UPLOAD_RATE)

    def run(self) -> None:
        """Main thread loop for peer connection."""
        try:
            if not self.sock:
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if not self._do_handshake():
                return
            if not self._send_interested():
                return
            self._start_message_loop()
        except Exception as e:
            print(f"Peer connection error ({self.ip}:{self.port}): {e}", flush=True)
        finally:
            self.cleanup()

    def _do_handshake(self) -> bool:
        """Perform BitTorrent protocol handshake.
        
        Returns:
            True if handshake successful, False otherwise
        """
        try:
            if self.sock is None:
                return False
                
            self.sock.settimeout(10)
            self.sock.connect((self.ip, self.port))
            self.sock.settimeout(5)
            
            # Send handshake
            hs = (struct.pack('!B', len(self.PROTOCOL_STRING)) +
                  self.PROTOCOL_STRING +
                  b'\x00' * 8 +  # Reserved bytes
                  self.info_hash +
                  self.peer_id)
                  
            self.sock.sendall(hs)
            
            # Receive and verify handshake
            resp = recv_n(self.sock, self.HANDSHAKE_LENGTH)
            if not resp or len(resp) < self.HANDSHAKE_LENGTH:
                print(f'Handshake failed from {self.ip} (incomplete)', flush=True)
                return False
                
            # Verify protocol
            pstrlen = resp[0]
            if pstrlen != len(self.PROTOCOL_STRING):
                print(f'Handshake failed from {self.ip} (wrong protocol length)', flush=True)
                return False
                
            if resp[1:20] != self.PROTOCOL_STRING:
                print(f'Handshake failed from {self.ip} (wrong protocol)', flush=True)
                return False
                
            # Verify info hash
            if resp[28:48] != self.info_hash:
                print(f'Handshake failed from {self.ip} (info hash mismatch)', flush=True)
                return False
                
            return True
        except Exception as e:
            print(f'Handshake failed from {self.ip}: {e}', flush=True)
            return False
            
        except Exception as e:
            print(f'Handshake failed from {self.ip}: {e}', flush=True)
            return False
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
            self.cleanup()
            
    def _start_message_loop(self) -> None:
        """Main message processing loop after handshake."""
        try:
            # Message loop
            while self.alive and not self.pieces_mgr.complete():
                try:
                    # Read message header (4 bytes for length)
                    header = recv_n(self.sock, 4)
                    if not header:
                        break
                        
                    # Parse message length    
                    length = struct.unpack('!I', header)[0]
                    if length == 0:  # Keep-alive message
                        continue
                        
                    # Read message payload
                    payload = recv_n(self.sock, length)
                    if not payload:
                        break
                        
                    # Handle message
                    msg_id = payload[0]
                    self._handle_message(msg_id, payload[1:])
                    
                    # Start request loop after receiving messages
                    if msg_id == MSG_UNCHOKE and not self.request_thread:
                        self.request_thread = threading.Thread(target=self.request_loop, daemon=True)
                        self.request_thread.start()
                        
                except Exception as e:
                    print(f"Error in message loop: {e}", flush=True)
                    if not self.alive:
                        break
                    time.sleep(0.1)  # Avoid tight loop on errors
                    
        except Exception as e:
            print(f"Error in message loop: {e}", flush=True)
            self.alive = False
                
        except Exception as e:
            print(f"Message loop error ({self.ip}:{self.port}): {e}", flush=True)
            
    def _handle_message(self, msg_id: int, payload: bytes) -> None:
        """Handle different types of peer messages."""
        try:
            if msg_id == MSG_UNCHOKE:
                print(f"Received UNCHOKE from {self.ip}", flush=True)
                self._handle_unchoke()
            elif msg_id == MSG_CHOKE:
                print(f"Received CHOKE from {self.ip}", flush=True)
                self._handle_choke() 
            elif msg_id == MSG_HAVE:
                print(f"Received HAVE from {self.ip}", flush=True)
                self._handle_have(payload)
            elif msg_id == MSG_BITFIELD:
                print(f"Received BITFIELD from {self.ip}", flush=True)
                self._handle_bitfield(payload)
            elif msg_id == MSG_PIECE:
                print(f"Received PIECE from {self.ip}", flush=True)
                self._handle_piece(payload)
        except Exception as e:
            print(f"Error handling message {msg_id} from {self.ip}: {e}", flush=True)

    def _handle_unchoke(self) -> None:
        """Handle UNCHOKE message from peer."""
        print(f"[DEBUG] Handling unchoke from {self.ip}", flush=True)
        print(f"[DEBUG] Current request_thread state: {self.request_thread}", flush=True)
        print(f"[DEBUG] Peer choking state before: {self.peer_choking}", flush=True)
        
        # Clear peer_choking first
        self.peer_choking = False
        print(f"[DEBUG] Peer choking state after: {self.peer_choking}", flush=True)
        
        # Start request thread if needed
        if not self.request_thread or not self.request_thread.is_alive():
            print(f"[DEBUG] Starting request thread for {self.ip}", flush=True)
            
            # Create and start request thread
            self.request_thread = threading.Thread(target=self.request_loop, daemon=True)
            self.request_thread.start()
            
            # Give thread a moment to start
            time.sleep(0.1)
            
            # Verify thread started successfully
            if self.request_thread.is_alive():
                print(f"[DEBUG] Request thread started and running: {self.request_thread.is_alive()}", flush=True)
            else:
                print(f"[DEBUG] Request thread failed to start", flush=True)
                self.request_thread = None
        else:
            print(f"[DEBUG] Request thread already running for {self.ip}", flush=True)

    def _handle_choke(self) -> None:
        """Handle CHOKE message from peer."""
        self.peer_choking = True

    def _handle_have(self, payload: bytes) -> None:
        """Handle HAVE message from peer."""
        idx = struct.unpack('!I', payload[0:4])[0]
        self.pieces_mgr.peer_has_piece(idx, (self.ip, self.port))

    def _handle_bitfield(self, payload: bytes) -> None:
        """Handle BITFIELD message from peer."""
        have_set = bitfield_bytes_to_set(payload, self.pieces_mgr.num_pieces)
        self.pieces_mgr.add_peer_bitfield((self.ip, self.port), have_set)

    def _handle_piece(self, payload: bytes) -> None:
        """Handle PIECE message from peer."""
        idx = struct.unpack('!I', payload[0:4])[0]
        begin = struct.unpack('!I', payload[4:8])[0]
        block = payload[8:]
            
        # Check if this is a new block or duplicate
        newly = self.pieces_mgr.add_block(idx, begin, block)
        if newly == 0:
            self.duplicate_count += 1
            if self.duplicate_count > 16:
                print(f"Too many duplicate blocks from {self.ip}, closing", flush=True)
                self.alive = False
        else:
            self.duplicate_count = 0
            
        self._clear_outstanding(idx, begin, len(block))

    def _send_interested(self) -> bool:
        """Send INTERESTED message to peer.
        
        Returns:
            True if message sent successfully, False otherwise
        """
        try:
            if not self.sock:
                return False
            self.sock.sendall(struct.pack('!IB', 1, MSG_INTERESTED))
            self.am_interested = True
            return True
        except Exception as e:
            print(f"Error sending interested message to {self.ip}: {e}", flush=True)
            return False
            
    def cleanup(self) -> None:
        """Clean up peer connection resources."""
        try:
            self.alive = False
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass
            self.sock = None
            try:
                self.pieces_mgr.remove_peer((self.ip, self.port))
            except Exception:
                pass
        except Exception as e:
            print(f"Error during cleanup for {self.ip}: {e}", flush=True)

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
        """Loop to request pieces from peer."""
        print(f"[DEBUG] Starting request loop for {self.ip}", flush=True)
        print(f"[DEBUG] Initial state: peer_choking={self.peer_choking}, pieces_mgr_complete={self.pieces_mgr.complete()}, alive={self.alive}", flush=True)
        
        while not self.pieces_mgr.complete() and self.alive:
            if self.peer_choking:
                print(f"[DEBUG] Peer {self.ip} is choking, waiting...", flush=True)
                time.sleep(0.1)
                continue
            
            if len(self.outstanding) >= self.max_outstanding:
                print(f"[DEBUG] Too many outstanding requests ({len(self.outstanding)}/{self.max_outstanding}) for {self.ip}, waiting...", flush=True)
                time.sleep(0.01)
                continue
                
            print(f"[DEBUG] Requesting next piece for {self.ip}", flush=True)
            want = self.pieces_mgr.next_request_and_reserve(prefer_peer=(self.ip, self.port))
            if not want:
                print(f"[DEBUG] No pieces to request from {self.ip}, waiting...", flush=True)
                time.sleep(0.1)
                continue
                
            index, begin, length = want
            if index is None or begin is None or length is None:
                print(f"[DEBUG] Invalid request parameters from {self.ip}: {want}", flush=True)
                continue
                
            print(f"[DEBUG] Got request parameters from {self.ip}: index={index}, begin={begin}, length={length}", flush=True)
                
            # Add to outstanding requests
            req = (index, begin, length)
            self.outstanding.add(req)
            
            # Send request
            try:
                msg = struct.pack('!IBIII', 13, MSG_REQUEST, index, begin, length)
                if self.sock and not self.sock.closed:
                    print(f"[DEBUG] Sending request for piece {index}, begin {begin}, length {length}", flush=True)
                    self.sock.sendall(msg)
                    print(f"[DEBUG] Request sent successfully", flush=True)
                else:
                    print(f"[DEBUG] Socket is not available for sending", flush=True)
            except Exception as e:
                print(f"[DEBUG] Error requesting piece from {self.ip}: {e}", flush=True)
                try:
                    self.outstanding.remove(req)
                except KeyError:
                    pass
                break
                
            time.sleep(0.01)
            
        # Clean up on exit
        self.cleanup()
