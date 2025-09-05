"""Test configuration and common utilities."""
import os
import hashlib
from typing import Dict, Any, Tuple

# Test constants
TEST_PORT = 6881
TEST_PEER_ID = b'-UT2060-' + b'0' * 12  # Fixed peer ID for reproducible tests

# Test data directory
TEST_DIR = os.path.join(os.path.dirname(__file__), 'test_data')
TEMP_DIR = os.path.join(os.path.dirname(__file__), 'temp')

def setup_test_dirs():
    """Create test directories if they don't exist."""
    os.makedirs(TEST_DIR, exist_ok=True)
    os.makedirs(TEMP_DIR, exist_ok=True)

def cleanup_test_dirs():
    """Remove temporary test files."""
    import shutil
    if os.path.exists(TEMP_DIR):
        shutil.rmtree(TEMP_DIR)

def create_test_file(size: int) -> tuple[str, bytes]:
    """Create a test file with random content.
    
    Args:
        size: Size of the file in bytes
        
    Returns:
        Tuple of (file path, SHA1 hash of content)
    """
    setup_test_dirs()
    path = os.path.join(TEST_DIR, f'test_file_{size}.dat')
    
    if not os.path.exists(path):
        data = os.urandom(size)
        with open(path, 'wb') as f:
            f.write(data)
        return path, hashlib.sha1(data).digest()
    
    with open(path, 'rb') as f:
        data = f.read()
    return path, hashlib.sha1(data).digest()

def create_test_torrent_data(file_sizes: list[int]) -> Dict[str, Any]:
    """Create test torrent metadata.
    
    Args:
        file_sizes: List of file sizes to include
        
    Returns:
        Dictionary with torrent metadata
    """
    piece_length = 32768  # 32KB
    files = []
    pieces = []
    total_size = 0
    
    for size in file_sizes:
        path, file_hash = create_test_file(size)
        files.append({
            'length': size,
            'path': [os.path.basename(path)]
        })
        total_size += size
        
    # Create pieces
    piece_data = b''
    for size in file_sizes:
        with open(create_test_file(size)[0], 'rb') as f:
            data = f.read()
            piece_data += data
            
    # Split into pieces and hash
    for i in range(0, len(piece_data), piece_length):
        piece = piece_data[i:i+piece_length]
        pieces.append(hashlib.sha1(piece).digest())
    
    # Create appropriate torrent metadata
    info = {
        'piece length': piece_length,
        'pieces': b''.join(pieces),
        'name': 'test_files'
    }
    
    if len(file_sizes) == 1:
        # Single file mode
        info['length'] = total_size
    else:
        # Multi file mode
        info['files'] = files
        
    return {
        'info': info,
        'announce': 'udp://tracker.example.com:6969',
        'announce-list': [
            ['udp://tracker1.example.com:6969'],
            ['http://tracker2.example.com:6969']
        ],
        'creation date': 1630000000,
        'created by': 'BitTorrent Test Suite',
        'encoding': 'UTF-8'
    }
