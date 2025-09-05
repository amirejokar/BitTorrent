"""Tests for torrent metadata parsing functionality."""
import os
import unittest
import hashlib
from bittorrent.torrent import Torrent
from bittorrent.bencode import bencode
from .conftest import create_test_torrent_data, TEST_DIR

class TestTorrent(unittest.TestCase):
    """Test cases for torrent metadata parsing."""

    def setUp(self):
        """Set up test files and data."""
        self.single_file_data = create_test_torrent_data([1024 * 1024])  # 1MB file
        self.multi_file_data = create_test_torrent_data([512 * 1024, 256 * 1024])  # 512KB + 256KB files
        
        # Create test torrent files
        self.single_file_path = os.path.join(TEST_DIR, 'single.torrent')
        self.multi_file_path = os.path.join(TEST_DIR, 'multi.torrent')
        
        with open(self.single_file_path, 'wb') as f:
            f.write(bencode(self.single_file_data))
        with open(self.multi_file_path, 'wb') as f:
            f.write(bencode(self.multi_file_data))

    def test_single_file_torrent(self):
        """Test parsing single file torrent."""
        torrent = Torrent(self.single_file_path)
        
        # Check basic metadata
        self.assertEqual(torrent.piece_length, self.single_file_data['info']['piece length'])
        self.assertEqual(torrent.name, self.single_file_data['info']['name'])
        
        # Check info hash
        expected_hash = hashlib.sha1(bencode(self.single_file_data['info'])).digest()
        self.assertEqual(torrent.info_hash, expected_hash)
        
        # Check file structure
        self.assertTrue(torrent.single)
        self.assertEqual(len(torrent.files), 1)
        self.assertEqual(torrent.length, 1024 * 1024)

    def test_multi_file_torrent(self):
        """Test parsing multi-file torrent."""
        torrent = Torrent(self.multi_file_path)
        
        # Check basic metadata
        self.assertEqual(torrent.piece_length, self.multi_file_data['info']['piece length'])
        self.assertEqual(torrent.name, self.multi_file_data['info']['name'])
        
        # Check info hash
        expected_hash = hashlib.sha1(bencode(self.multi_file_data['info'])).digest()
        self.assertEqual(torrent.info_hash, expected_hash)
        
        # Check file structure
        self.assertFalse(torrent.single)
        self.assertEqual(len(torrent.files), 2)
        self.assertEqual(torrent.length, 768 * 1024)  # 512KB + 256KB

    def test_invalid_torrent(self):
        """Test handling of invalid torrent files."""
        invalid_path = os.path.join(TEST_DIR, 'invalid.torrent')
        
        # Test with empty file
        with open(invalid_path, 'wb') as f:
            f.write(b'')
        
        with self.assertRaises(ValueError):
            Torrent(invalid_path)
            
        # Test with invalid bencode
        with open(invalid_path, 'wb') as f:
            f.write(b'invalid data')
            
        with self.assertRaises(ValueError):
            Torrent(invalid_path)
            
        # Test with missing required fields
        with open(invalid_path, 'wb') as f:
            f.write(bencode({}))
            
        with self.assertRaises(ValueError):
            Torrent(invalid_path)

    def test_announce_lists(self):
        """Test handling of announce URLs."""
        torrent = Torrent(self.single_file_path)
        
        # Check primary announce URL
        self.assertEqual(torrent.announce, self.single_file_data['announce'].encode())
        
        # Check announce-list
        expected_announces = [url[0] for url in self.single_file_data['announce-list']]
        self.assertEqual(len(torrent.announce_list), len(expected_announces))
        for url in expected_announces:
            self.assertIn(url.encode(), torrent.announce_list)

    def test_piece_hashes(self):
        """Test piece hash extraction and validation."""
        torrent = Torrent(self.single_file_path)
        
        # Check number of pieces
        pieces_raw = self.single_file_data['info']['pieces']
        expected_num_pieces = len(pieces_raw) // 20
        self.assertEqual(torrent.num_pieces, expected_num_pieces)
        
        # Check individual piece hashes
        for i in range(expected_num_pieces):
            expected_hash = pieces_raw[i*20:(i+1)*20]
            self.assertEqual(torrent.piece_hashes[i], expected_hash)

if __name__ == '__main__':
    unittest.main()
