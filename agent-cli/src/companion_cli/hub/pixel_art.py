"""Load and validate local Rust-rendered terminal art, never provider output."""
from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path
from .display_cells import cell_width, cells

_SGR = re.compile(r'\x1b\[(?:0|0;(?:32|33|36|37);(?:42|43|46|47|49))m')
_MAX_OUTPUT = 32_768


def validate_half_block_frame(value: object) -> tuple[str, ...]:
    if not isinstance(value, dict) or value.get('version') != 1 or value.get('uses_color') is not True or value.get('uses_unicode') is not True:
        raise ValueError('Invalid pixel-art frame')
    columns, rows, lines = value.get('columns'), value.get('rows'), value.get('lines')
    if (type(columns) is not int or not 1 <= columns <= 32 or type(rows) is not int or not 1 <= rows <= 8
            or not isinstance(lines, list) or len(lines) != rows):
        raise ValueError('Invalid pixel-art dimensions')
    for line in lines:
        if not isinstance(line, str) or len(line.encode('utf-8')) > 4096:
            raise ValueError('Invalid pixel-art line')
        stripped = _SGR.sub('', line)
        if len(stripped) != columns or any(char not in ' ▀▄' for char in stripped):
            raise ValueError('Unsafe pixel-art line')
    return tuple(line + '\x1b[0m' for line in lines)


def load_presets(executable: Path, crystal_file: Path | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Render bounded presets or an explicitly selected crystal pixel grid."""
    custom_crystal = None
    if crystal_file is not None:
        with crystal_file.open('rb') as source:
            contents = source.read(4097)
        if len(contents) > 4096:
            raise ValueError('Custom crystal file is too large')
        custom = json.loads(contents)
        if not isinstance(custom, dict) or type(custom.get('version')) is not int or custom.get('version') != 1 or custom.get('mode') != 'half_block':
            raise ValueError('Invalid custom crystal')
        rows = custom.get('pixels')
        if (not isinstance(rows, list) or len(rows) not in (7, 8)
                or any(not isinstance(row, str) or len(row) != 7 or any(c not in '01234' for c in row) for row in rows)):
            raise ValueError('Custom crystal must be a 7 by 7 or 7 by 8 pixel grid')
        custom_crystal = rows
    frames = []
    for name, expected_rows, expected_columns in (('companion', 5, 9), ('crystal', 4, 7)):
        image = {'pixels': custom_crystal} if name == 'crystal' and custom_crystal is not None else {'sprite': name}
        request = json.dumps({'version': 1, 'mode': 'half_block', **image,
                              'max_columns': 32, 'max_rows': 8}) + '\n'
        process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        captured: list[bytes] = []
        assert process.stdin is not None and process.stdout is not None
        def read_output() -> None:
            try:
                captured.append(process.stdout.read(_MAX_OUTPUT + 1))
            finally:
                process.stdout.close()
        reader = threading.Thread(target=read_output, daemon=True, name='cof-ai-pixel-output')
        reader.start()
        try:
            process.stdin.write(request.encode('utf-8'))
            process.stdin.close()
            status = process.wait(timeout=3)
            reader.join(timeout=.5)
            if status != 0 or reader.is_alive() or not captured:
                raise ValueError('Pixel-art renderer failed')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
            if not process.stdin.closed:
                process.stdin.close()
        if len(captured[0]) > _MAX_OUTPUT:
            raise ValueError('Pixel-art frame exceeds limit')
        frame = validate_half_block_frame(json.loads(captured[0]))
        if len(frame) != expected_rows or visible_width(frame[0]) != expected_columns:
            raise ValueError('Unexpected pixel-art preset dimensions')
        frames.append(frame)
    return frames[0], frames[1]


def visible_width(line: str) -> int:
    """Count the cells used by validated ASCII and half-block preset lines."""
    return cells(_SGR.sub('', line))


def clip_styled(line: str, limit: int) -> str:
    """Clip generated SGR art without cutting an escape sequence in half."""
    output = []
    index = cells = 0
    while index < len(line):
        match = _SGR.match(line, index)
        if match:
            output.append(match.group())
            index = match.end()
        else:
            width = cell_width(line[index])
            if cells + width > limit:
                break
            output.append('?' if line[index] == '\x1b' else line[index])
            index += 1
            cells += width
    output.append('\x1b[0m')
    return ''.join(output)
