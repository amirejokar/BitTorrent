"""Tests for bencode encoding/decoding functionality."""
import unittest
from bittorrent.bencode import bencode, bdecode

class TestBencode(unittest.TestCase):
    """Test cases for bencode encoding and decoding."""

    def test_encode_string(self):
        """Test encoding strings."""
        self.assertEqual(bencode("test"), b"4:test")
        self.assertEqual(bencode("hello world"), b"11:hello world")
        self.assertEqual(bencode(""), b"0:")

    def test_encode_integer(self):
        """Test encoding integers."""
        self.assertEqual(bencode(42), b"i42e")
        self.assertEqual(bencode(0), b"i0e")
        self.assertEqual(bencode(-42), b"i-42e")

    def test_encode_list(self):
        """Test encoding lists."""
        self.assertEqual(bencode([]), b"le")
        self.assertEqual(bencode([1, 2, 3]), b"li1ei2ei3ee")
        self.assertEqual(bencode(["test", 42]), b"l4:testi42ee")

    def test_encode_dict(self):
        """Test encoding dictionaries."""
        self.assertEqual(bencode({}), b"de")
        self.assertEqual(
            bencode({"test": 42}),
            b"d4:testi42ee"
        )
        self.assertEqual(
            bencode({"a": 1, "b": 2}),
            b"d1:ai1e1:bi2ee"
        )

    def test_decode_string(self):
        """Test decoding strings."""
        self.assertEqual(bdecode(b"4:test"), "test")
        self.assertEqual(bdecode(b"11:hello world"), "hello world")
        self.assertEqual(bdecode(b"0:"), "")

    def test_decode_integer(self):
        """Test decoding integers."""
        self.assertEqual(bdecode(b"i42e"), 42)
        self.assertEqual(bdecode(b"i0e"), 0)
        self.assertEqual(bdecode(b"i-42e"), -42)

    def test_decode_list(self):
        """Test decoding lists."""
        self.assertEqual(bdecode(b"le"), [])
        self.assertEqual(bdecode(b"li1ei2ei3ee"), [1, 2, 3])
        self.assertEqual(bdecode(b"l4:testi42ee"), ["test", 42])

    def test_decode_dict(self):
        """Test decoding dictionaries."""
        self.assertEqual(bdecode(b"de"), {})
        self.assertEqual(
            bdecode(b"d4:testi42ee"),
            {"test": 42}
        )
        self.assertEqual(
            bdecode(b"d1:ai1e1:bi2ee"),
            {"a": 1, "b": 2}
        )

    def test_invalid_input(self):
        """Test handling of invalid input."""
        with self.assertRaises(ValueError):
            bdecode(b"invalid")  # Invalid format
        with self.assertRaises(ValueError):
            bdecode(b"i42")  # Unterminated integer
        with self.assertRaises(ValueError):
            bdecode(b"4:test5")  # Extra data after valid bencode
        with self.assertRaises(ValueError):
            bdecode(b"d1:ai1e1:a")  # Unterminated dict
            
        # Additional validation tests
        with self.assertRaises(ValueError):
            bdecode(b"4:a")  # String too short
        with self.assertRaises(ValueError):
            bdecode(b"i12.3e")  # Invalid integer
        with self.assertRaises(ValueError):
            bdecode(b"l1:a")  # Unterminated list

if __name__ == '__main__':
    unittest.main()
