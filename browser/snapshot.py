"""Freeze an explicitly public build directory, never bind it into the browser."""
import base64
from contextlib import ExitStack
import fcntl
import json
import os
import re
import stat
import sys

MAX_ENTRIES = 256
MAX_FILE = 4 << 20
MAX_TOTAL = 16 << 20
TEXT = {'html': 'text/html', 'css': 'text/css', 'js': 'text/javascript',
        'mjs': 'text/javascript', 'svg': 'image/svg+xml'}
BINARY = {
    'png': ('image/png', b'\x89PNG\r\n\x1a\n'), 'jpg': ('image/jpeg', b'\xff\xd8\xff'),
    'jpeg': ('image/jpeg', b'\xff\xd8\xff'), 'gif': ('image/gif', b'GIF8'),
    'webp': ('image/webp', b'RIFF'), 'ico': ('image/x-icon', b'\0\0\x01\0'),
    'woff2': ('font/woff2', b'wOF2'),
}
NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}')
PRIVATE = re.compile(r'(^|[._-])(node_modules|src|secrets?|private|credentials?|passwords?|'
                     r'config|env|tokens?|(?:api[_-]?)?keys?|backup|pem|pfx|maps?)([._-]|$)', re.I)
# Tripwires, not a proof of publicness. The operator must review the export.
MARKER = re.compile(rb'sourceMappingURL|sourcesContent|-----BEGIN [^\r\n]{0,48}PRIVATE KEY-----|'
                    rb'\bBearer\s+[a-z0-9._~-]{8,}|(?<![a-z0-9])(?:api[_-]?key|private[_-]?key|'
                    rb'access[_-]?(?:key|token)|client[_-]?secret|token|secret|password)["\']?\s*[:=]\s*'
                    rb'(?:["\'`][^"\'`]|[a-z0-9_-]{8,})', re.I)


class Rejected(Exception):
    pass


def check(condition, reason):
    if not condition:
        raise Rejected(reason)


def mount_id(fd):
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as info:
        for line in info:
            if line.startswith('mnt_id:'):
                return int(line.split()[1])
    raise Rejected('missing mount identity')


def stamp(fd):
    s = os.fstat(fd)
    return s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def asset(ext, data):
    check(not MARKER.search(data), 'private or source-map marker')
    if ext in TEXT:
        text = data.decode('utf-8')
        check('\0' not in text, 'invalid text')
        if ext == 'html':
            check(text.strip(), 'empty HTML')
        if ext == 'svg':
            check('<svg' in text and '<!DOCTYPE' not in text and '<!ENTITY' not in text, 'invalid SVG')
        return TEXT[ext] + '; charset=utf-8'
    mime, magic = BINARY[ext]
    check(data.startswith(magic) and (ext != 'webp' or data[8:12] == b'WEBP'), 'invalid asset header')
    return mime


def freeze(directory):
    # Pin *each* component, including the supplied root's ancestors. O_PATH
    # lets us inspect the type without opening a device, pipe or socket for I/O.
    check(not any(c in directory for c in ':?#\0') and not directory.startswith('//'), 'expected a directory')
    parts = [part for part in directory.split('/') if part not in ('', '.')]
    check(0 < len(parts) <= 64 and not any(p.startswith('.') for p in parts), 'unsafe directory')
    with ExitStack() as opened:
        def pin(name, parent=None, flags=0):
            fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | flags, dir_fd=parent)
            opened.callback(os.close, fd)
            return fd

        def root_fd():
            parent = pin('/' if directory.startswith('/') else '.')
            for part in parts:
                parent = pin(part, parent, os.O_DIRECTORY)
            return parent

        root = root_fd()
        mount = mount_id(root)
        seen = {root: stamp(root)}
        files = {}
        total = 0

        def walk(parent, prefix='', depth=0):
            nonlocal total
            check(depth <= 8, 'directory too deep')
            with os.scandir(f'/proc/self/fd/{parent}') as entries:
                for entry in entries:
                    name = entry.name
                    path = prefix + name
                    check(len(seen) - 1 < MAX_ENTRIES, 'too many entries')  # exclude root
                    check(NAME.fullmatch(name) and '..' not in name and len(path) <= 384 and
                          not PRIVATE.search(name), 'unsupported or private name')
                    fd = pin(name, parent)
                    check(mount_id(fd) == mount, 'nested mount')
                    seen[fd] = stamp(fd)
                    _, _, mode, links, size, *_ = seen[fd]
                    if stat.S_ISDIR(mode):
                        walk(fd, path + '/', depth + 1)
                        continue
                    check(stat.S_ISREG(mode) and links == 1 and not mode & 0o7111, 'not a plain asset')
                    ext = name.rpartition('.')[2].lower()
                    check('.' in name and (ext in TEXT or ext in BINARY), 'unsupported asset type')
                    total += size
                    check(size <= MAX_FILE and total <= MAX_TOTAL, 'asset budget exceeded')
                    files[path] = (fd, size, ext)

        walk(root)
        check('index.html' in files, 'missing index.html')
        # No name-based reopen. Read only approved pinned inodes, bounded by
        # their original size, then recheck the whole inventory before export.
        bundle = []
        for path, (fd, size, ext) in sorted(files.items()):
            with open(f'/proc/self/fd/{fd}', 'rb') as src:
                data = src.read(size + 1)
            check(len(data) == size, 'asset changed')
            bundle.append(['/' + path, asset(ext, data), base64.b64encode(data).decode('ascii')])
        check(stamp(root_fd()) == seen[root] and all(stamp(fd) == old for fd, old in seen.items()),
              'directory changed during capture')
        return bundle


def launch(directory, bwrap, *args):
    bundle = freeze(directory)
    fd = os.memfd_create('public-preview', os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    with open(fd, 'w', encoding='ascii', closefd=False) as out:
        json.dump(bundle, out, separators=(',', ':'))
    fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_SHRINK |
                fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
    os.lseek(fd, 0, os.SEEK_SET)
    check(fd >= 3, 'expected stdio')
    if fd != 3:
        os.dup2(fd, 3)
    os.set_inheritable(3, True)
    os.closerange(4, os.sysconf('SC_OPEN_MAX'))
    # No host directory or path is passed on. Bubblewrap consumes the sealed
    # descriptor and mounts a read-only copy inside this job only.
    os.execve(bwrap, [bwrap, '--ro-bind-data', '3', '/app/demo.json', *args], {})


if __name__ == '__main__':
    try:
        launch(*sys.argv[1:])
    except (OSError, ValueError, Rejected) as error:
        reason = str(error) if isinstance(error, Rejected) else 'unreadable or unsafe input'
        sys.exit('browser preview refused: ' + reason)
