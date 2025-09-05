"""Tests for pieces management functionality."""
import os
import unittest
import hashlib
from bittorrent.bencode import bencode
from bittorrent.pieces import PiecesManager
from bittorrent.torrent import Torrent
from .conftest import create_test_torrent_data, TEST_DIR, TEMP_DIR, setup_test_dirs, cleanup_test_dirs

class TestPiecesManager(unittest.TestCase):
    """Test cases for piece management and verification."""

    def setUp(self):
        """Set up test environment."""
        setup_test_dirs()
        
        # Create test torrent
        self.torrent_data = create_test_torrent_data([1024 * 1024])  # 1MB file
        self.torrent_path = os.path.join(TEST_DIR, 'test.torrent')
        with open(self.torrent_path, 'wb') as f:
            f.write(bencode(self.torrent_data))
            
        self.torrent = Torrent(self.torrent_path)
        self.pieces_mgr = PiecesManager(self.torrent, TEMP_DIR)

    def tearDown(self):
        """Clean up test environment."""
        cleanup_test_dirs()

    def test_initialization(self):
        """Test proper initialization of PiecesManager."""
        self.assertEqual(self.pieces_mgr.piece_length, self.torrent.piece_length)
        self.assertEqual(self.pieces_mgr.num_pieces, self.torrent.num_pieces)
        self.assertEqual(len(self.pieces_mgr.have), self.torrent.num_pieces)
        self.assertEqual(len(self.pieces_mgr.buffers), self.torrent.num_pieces)
        self.assertFalse(any(self.pieces_mgr.have))

    def test_add_block(self):
        """Test adding blocks to pieces."""
        # Get expected piece hash
        piece_index = 0
        piece_hash = self.torrent.piece_hashes[piece_index]
        piece_length = self.pieces_mgr.piece_length
        
        # Create piece data and calculate its hash
        piece_data = bytes([i % 256 for i in range(piece_length)])  # Deterministic test data
        piece_hash_actual = hashlib.sha1(piece_data).digest()
        
        # Update torrent's piece hash to match our test data
        self.torrent.piece_hashes[piece_index] = piece_hash_actual
        
        # Add block by block
        block_size = 16384  # 16KB blocks
        for offset in range(0, len(piece_data), block_size):
            block = piece_data[offset:offset + block_size]
            result = self.pieces_mgr.add_block(piece_index, offset, block)
            self.assertTrue(result > 0)  # Should return number of new bytes

    def test_next_request(self):
        """Test piece request selection."""
        # Add some peer availability
        peer = ('127.0.0.1', 6881)
        for i in range(self.pieces_mgr.num_pieces):
            self.pieces_mgr.peer_has_piece(i, peer)
            
        # Get next request
        request = self.pieces_mgr.next_request_and_reserve()
        self.assertIsNotNone(request)
        self.assertEqual(len(request), 3)  # Should return (index, begin, length)
        
        # Verify the request is properly reserved
        index, begin, length = request
        self.assertGreater(self.pieces_mgr.requested_maps[index][begin], 0)

    def test_piece_verification(self):
        """Test piece hash verification."""
        piece_index = 0
        invalid_data = os.urandom(self.pieces_mgr.piece_length)
        
        # Add invalid piece data
        self.pieces_mgr.add_block(piece_index, 0, invalid_data)
        
        # Should not verify due to hash mismatch
        self.assertFalse(self.pieces_mgr.have[piece_index])
        
        # Verify received counts are reset
        self.assertEqual(self.pieces_mgr.received_counts[piece_index], 0)

    def test_peer_management(self):
        """Test peer tracking functionality."""
        peer1 = ('127.0.0.1', 6881)
        peer2 = ('127.0.0.1', 6882)
        
        # Add peer bitfield
        have_set = {0, 2, 4}
        self.pieces_mgr.add_peer_bitfield(peer1, have_set)
        
        # Verify peer is tracked for correct pieces
        for i in range(self.pieces_mgr.num_pieces):
            if i in have_set:
                self.assertIn(peer1, self.pieces_mgr.piece_peers[i])
            else:
                self.assertNotIn(peer1, self.pieces_mgr.piece_peers[i])
                
        # Remove peer
        self.pieces_mgr.remove_peer(peer1)
        for peers in self.pieces_mgr.piece_peers:
            self.assertNotIn(peer1, peers)

    def test_reservation_timeout(self):
        """Test piece reservation timeout handling."""
        # Get a piece request
        request = self.pieces_mgr.next_request_and_reserve()
        self.assertIsNotNone(request)
        
        # Force timeout
        index, begin, length = request
        self.pieces_mgr.requested_maps[index][begin] = 0.0
        
        # Verify piece can be re-requested
        new_request = self.pieces_mgr.next_request_and_reserve()
        self.assertEqual(new_request, request)

if __name__ == '__main__':
    unittest.main()
