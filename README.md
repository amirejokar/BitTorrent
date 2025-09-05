# let`s GO
```bash
python cli.py path/to/file.torrent --port 6881 --outdir ./downloads

# Python BitTorrent Client

A lightweight, efficient BitTorrent client implementation in Python that supports both single and multi-file torrents, multiple trackers (HTTP/UDP), and proper piece management.

## Features

- ✨ Full BitTorrent protocol implementation
- 🔄 Support for both HTTP and UDP trackers
- 📦 Single and multi-file torrent support
- ⚡ Efficient piece management and verification
- 🔍 Proper hash verification for data integrity
- 🚦 Rate limiting for bandwidth control
- 🔄 Automatic retry mechanisms for failed connections
- 📊 Progress monitoring and reporting

## Requirements

- Python 3.7+
- No external dependencies required!

## Installation

1. Clone the repository:
```bash
git clone https://github.com/yourusername/bittorrent-client.git
cd bittorrent-client
```

2. Create a virtual environment (optional but recommended):
```bash
python -m venv venv
source venv/bin/activate  # On Windows use: venv\Scripts\activate
```

## Usage

Basic usage:
```bash
python cli.py <torrent_file> --port <port> --outdir <download_directory>
```

Example:
```bash
python cli.py example.torrent --port 6881 --outdir ./downloads
```

### Command Line Options

- `torrent_file`: Path to the .torrent file
- `--port`: Port to listen on for peer connections (default: 6881)
- `--outdir`: Directory to save downloaded files (default: ./downloads)
- `--max-peers`: Maximum number of peer connections (default: 50)

## Architecture

The client is built with a modular architecture:

- `client.py`: Main client implementation and coordination
- `torrent.py`: Torrent file parser and metadata handling
- `trackers.py`: Tracker communication (HTTP/UDP protocols)
- `peer.py`: Peer wire protocol implementation
- `pieces.py`: Piece management and verification
- `bencode.py`: Bencode encoding/decoding utilities
- `ratelimit.py`: Bandwidth management
- `retry.py`: Connection retry mechanisms
- `logging.py`: Logging configuration

## Technical Features

### Performance
- Memory-efficient piece-based buffering
- Configurable rate limiting for bandwidth control
- Connection pooling for multiple peers
- Non-blocking I/O operations
- Progress monitoring and reporting

### Error Handling
- Robust error handling for:
  - Invalid/corrupted torrent files
  - Failed tracker connections (with exponential backoff)
  - Peer disconnections
  - Hash verification failures
  - Network timeouts

### Protocol Support
- Full BitTorrent protocol v1.0
- HTTP and UDP tracker protocols
- Peer wire protocol with all standard messages
- Proper peer handshake implementation
- Hash verification for data integrity

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request. For major changes, please open an issue first to discuss what you would like to change.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

### Development Setup

1. Clone your fork:
```bash
git clone https://github.com/yourusername/bittorrent-client.git
cd bittorrent-client
```

2. Set up development environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows use: venv\Scripts\activate
```

3. Run tests:
```bash
python -m unittest discover tests
```

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Built based on the official [BitTorrent Protocol Specification](https://www.bittorrent.org/beps/bep_0003.html)
- Inspired by various open-source BitTorrent implementations

## Project Status

This project is actively maintained. Features in development:
- DHT support for decentralized peer discovery
- Extended protocol support (BEP 10)
- Improved UI for progress visualization
- Enhanced rate limiting controls

Feel free to open issues or contribute to these upcoming features!
