import os
import hashlib
from typing import List, Tuple, Any

from .bencode import bdecode, bencode


class Torrent:
    def __init__(self, path: str):
        raw = open(path, 'rb').read()
        meta = bdecode(raw)
        if not isinstance(meta, dict):
            raise ValueError('invalid torrent file')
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
            # single fil torrent
            self.single = True
            self.length = self.info.get('length')
            self.files = [(self.name, self.length)]
        else:
            # multi file torr
            self.single = False
            files_meta = self.info.get('files', [])
            self.files = []
            total = 0
            for f in files_meta:
                ln = f.get('length')
                path_elems = [p.decode('utf-8') if isinstance(p, bytes) else p for p in f.get('path')]
                path = os.path.join(*path_elems)
                self.files.append((path, ln))
                total += ln
            self.length = total

    def __repr__(self) -> str:
        return f"<Torrent name={self.name!r} size={self.length} pieces={self.num_pieces}>"
