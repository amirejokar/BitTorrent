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
        if not isinstance(meta, dict):
            raise ValueError('invalid torrent file')
            
        self.meta = meta
        
        # Handle announce URL
        announce = meta.get('announce')
        if announce is None:
            raise ValueError('missing announce URL')
        self.announce = announce.encode() if isinstance(announce, str) else announce
        
        # Handle announce list
        raw_announce_list = meta.get('announce-list', [])
        self.announce_list = []
        if isinstance(raw_announce_list, list):
            for tier in raw_announce_list:
                if isinstance(tier, list):
                    for announce in tier:
                        announce_bytes = announce.encode() if isinstance(announce, str) else announce
                        self.announce_list.append(announce_bytes)
                elif tier:  # single announce in tier
                    announce_bytes = tier.encode() if isinstance(tier, str) else tier
                    self.announce_list.append(announce_bytes)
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

        # Check if this is a single file or multi-file torrent
        if not self.info:
            raise ValueError('missing info dictionary')
            
        if not self.info:
            raise ValueError('missing info dictionary')
            
        # Check for single file torrent
        length = self.info.get('length')
        if length is not None:
            if not isinstance(length, int):
                raise ValueError('invalid length')
            self.single = True
            self.length = length
            self.files = [(self.name, self.length)]
            return
            
        # Handle multi file torrent
        files = self.info.get('files')
        if not files:
            raise ValueError('missing both length and files')
            
        if not isinstance(files, list):
            raise ValueError('invalid files list')
            
        # Process multi-file torrent
        self.single = False
        self.files = []
        self.length = 0
        for f in files:
            if not isinstance(f, dict):
                raise ValueError('invalid file entry')
            file_length = f.get('length')
            if not isinstance(file_length, int):
                raise ValueError('invalid file length')
            file_path = f.get('path', [])
            if not isinstance(file_path, list):
                raise ValueError('invalid file path')
            path_str = os.path.join(*file_path) if file_path else ''
            self.files.append((path_str, file_length))
            self.length += file_length
        else:
            # Multi-file torrent
            self.single = False
            files_meta = self.info.get('files')
            if not isinstance(files_meta, list):
                raise ValueError('missing or invalid files list')
                
            self.files = []
            total = 0
            for f in files_meta:
                if not isinstance(f, dict):
                    raise ValueError('invalid file entry')
                    
                ln = f.get('length')
                if not isinstance(ln, int):
                    raise ValueError('invalid file length')
                    
                path_list = f.get('path')
                if not isinstance(path_list, list):
                    raise ValueError('invalid file path')
                    
                # Handle path elements that might be bytes or str
                path_elems = []
                for p in path_list:
                    if isinstance(p, bytes):
                        try:
                            p = p.decode('utf-8')
                        except UnicodeDecodeError:
                            raise ValueError('invalid path encoding')
                    elif not isinstance(p, str):
                        raise ValueError('invalid path element type')
                    path_elems.append(p)
                
                path = os.path.join(*path_elems)
                if not path:
                    raise ValueError('empty file path')
                    
                self.files.append((path, ln))
                total += ln
            self.length = total

    def __repr__(self) -> str:
        return f"<Torrent name={self.name!r} size={self.length} pieces={self.num_pieces}>"
