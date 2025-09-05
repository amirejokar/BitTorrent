import argparse
from bittorrent.client import SimpleClient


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
