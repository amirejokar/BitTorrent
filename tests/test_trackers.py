"""Tests for tracker communication functionality."""
import unittest
from unittest.mock import patch, MagicMock
import socket
import struct
from bittorrent.trackers import TrackerHTTP, TrackerUDP, parse_compact_peers
from bittorrent.bencode import bencode
from .conftest import TEST_PEER_ID

class TestTrackers(unittest.TestCase):
    """Test cases for tracker communication."""

    def setUp(self):
        """Set up test data."""
        self.info_hash = b'a' * 20
        self.peer_id = TEST_PEER_ID
        self.port = 6881
        self.left = 1024 * 1024  # 1MB

    def test_parse_compact_peers(self):
        """Test parsing of compact peer format."""
        # Test empty input
        self.assertEqual(parse_compact_peers(b''), [])
        
        # Test single peer
        peer_data = socket.inet_aton('127.0.0.1') + struct.pack('!H', 6881)
        peers = parse_compact_peers(peer_data)
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0], ('127.0.0.1', 6881))
        
        # Test multiple peers
        peer_data = (
            socket.inet_aton('127.0.0.1') + struct.pack('!H', 6881) +
            socket.inet_aton('192.168.1.1') + struct.pack('!H', 6882)
        )
        peers = parse_compact_peers(peer_data)
        self.assertEqual(len(peers), 2)
        self.assertEqual(peers[0], ('127.0.0.1', 6881))
        self.assertEqual(peers[1], ('192.168.1.1', 6882))

    @patch('urllib.request.urlopen')
    def test_http_tracker(self, mock_urlopen):
        """Test HTTP tracker communication."""
        tracker = TrackerHTTP(
            'http://tracker.example.com:6969/announce',
            self.info_hash,
            self.peer_id,
            self.port,
            self.left
        )
        
        # Mock successful response
        mock_response = MagicMock()
        peer_data = socket.inet_aton('127.0.0.1') + struct.pack('!H', 6881)
        mock_response.read.return_value = bencode({
            'interval': 1800,
            'peers': peer_data
        })
        mock_urlopen.return_value.__enter__.return_value = mock_response
        
        peers = tracker.announce()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0], ('127.0.0.1', 6881))
        
        # Verify correct request parameters
        args, kwargs = mock_urlopen.call_args
        url = args[0]
        self.assertIn('info_hash=', url)
        self.assertIn('peer_id=', url)
        self.assertIn('port=6881', url)
        self.assertIn('uploaded=0', url)
        self.assertIn('downloaded=0', url)
        self.assertIn(f'left={self.left}', url)
        self.assertIn('compact=1', url)
        
        # Test error handling
        mock_urlopen.side_effect = Exception("Network error")
        peers = tracker.announce()
        self.assertEqual(peers, [])

    @patch('socket.socket')
    def test_udp_tracker(self, mock_socket):
        """Test UDP tracker communication."""
        tracker = TrackerUDP(
            'udp://tracker.example.com:6969/announce',
            self.info_hash,
            self.peer_id,
            self.port,
            self.left
        )
        
        # Mock socket for connection ID exchange
        mock_sock = MagicMock()
        mock_socket.return_value = mock_sock
        
        def make_response(*args, **kwargs):
            # Get the sent data from the last call
            sent_data = mock_sock.sendto.call_args[0][0]
            
            if len(mock_sock.sendto.call_args_list) == 1:
                # Connection request - extract transaction ID
                transaction_id = struct.unpack('!I', sent_data[12:16])[0]
                return (
                    struct.pack('!IIQ', 0, transaction_id, 0x41727101980),
                    ('127.0.0.1', 6969)
                )
            else:
                # Announce request - extract transaction ID
                transaction_id = struct.unpack('!I', sent_data[12:16])[0]
                return (
                    struct.pack('!IIIII', 1, transaction_id, 1800, 1, 1) +
                    socket.inet_aton('127.0.0.1') +
                    struct.pack('!H', 6881),
                    ('127.0.0.1', 6969)
                )
                
        # Setup mock responses
        mock_sock.recvfrom.side_effect = make_response
        
        peers = tracker.announce()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0], ('127.0.0.1', 6881))
        
        # Verify correct UDP protocol messages
        connection_msg = mock_sock.sendto.call_args_list[0][0][0]
        self.assertEqual(len(connection_msg), 16)  # Connection message size
        
        announce_msg = mock_sock.sendto.call_args_list[1][0][0]
        self.assertEqual(len(announce_msg), 98)  # Announce message size
        
        # Test error handling
        mock_sock.recvfrom.side_effect = socket.timeout()
        peers = tracker.announce()
        self.assertEqual(peers, [])

if __name__ == '__main__':
    unittest.main()
