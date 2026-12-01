"""Explicit user image submission; Rust owns bounded file packaging."""
import json
import subprocess
from pathlib import Path


class ImagePrompt(str):
    def __new__(cls, text, image):
        value = super().__new__(cls, text)
        value.images = tuple(image) if isinstance(image, (list, tuple)) else (image,)
        value.image = value.images[0]
        return value


def command(hub, args):
    from .terminal import safe_text
    listing = bool(args) and args[0] == '--list'
    if listing:
        if len(args) > 2:
            raise ValueError('Use /image --list [DIRECTORY]')
        args = ('--list', args[1] if len(args) == 2 else '.')
    if len(args) < 2:
        raise ValueError('Use /image --list [DIRECTORY], /image --inspect PATH, or /image "PATH.png-or-jpg" QUESTION')
    inspect = args[0] == '--inspect'
    if inspect and len(args) != 2:
        raise ValueError('Use /image --inspect "PATH.png-or-jpg"')
    compare = args[0] == '--compare'
    if compare:
        try:
            separator = args.index('--', 1)
        except ValueError as error:
            raise ValueError('Use /image --compare "REFERENCE" "RESULT" -- QUESTION') from error
        paths, words = args[1:separator], args[separator + 1:]
        if not 2 <= len(paths) <= 4:
            raise ValueError('Compare 2 to 4 images in one turn')
    elif inspect or listing:
        paths, words = args[1:2], []
    else:
        paths, words = args[:1], args[1:]
    question = ' '.join(words)
    local = inspect or listing
    if not local and (not question.strip() or len(question) > 16000):
        raise ValueError('Image question must contain 1 to 16000 characters')
    name = hub.active()
    if name is None:
        raise ValueError('Select a session to establish the workspace first')
    session = hub.manager.sessions[name]
    if not local and not getattr(session.adapter, 'supports_image_input', lambda: False)():
        raise ValueError('This session does not advertise supported image input. No image sent.')
    if not local and (session.status != 'ready' or session.busy):
        raise ValueError('Wait until the selected session is ready')
    backend = Path(hub._command_backend_executable)
    executable = backend.with_name('cofai-image.exe' if backend.suffix == '.exe' else 'cofai-image')
    if not executable.is_file():
        raise ValueError('Build the Rust binaries to enable image input (cofai-image.exe missing)')
    try:
        arguments = [str(executable), *(['--list'] if listing else ['--inspect'] if inspect else ['--batch'] if compare else []),
                     str(session.adapter.workspace), *paths]
        result = subprocess.run(arguments,
                                capture_output=True, timeout=10,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as error:
        raise ValueError('Image packaging timed out. No image sent.') from error
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', errors='replace').strip() or 'Image packaging failed')
    packaged = json.loads(result.stdout)
    if listing:
        lines = ['[Local images: no images sent; header checks only]']
        for item in packaged['images']:
            detail = ('Unavailable for attachment: ' + item['error']) if 'error' in item else (
                f"{item['mimeType']} | {item['width']}x{item['height']} | {item['bytes']} bytes")
            lines.append(safe_text(f"{item['path']} | {detail}"))
        if not packaged['images']:
            lines.append('No PNG/JPEG filenames found in this directory.')
        if packaged['truncated']:
            lines.append('Partial listing: limited to 50 image candidates or 1000 directory entries.')
        lines.append('One directory only. Use /image "PATH" QUESTION to send a chosen image.')
        hub.lines[name].extend(lines)
        hub._scroll_to_entry_start('\n'.join(lines), name)
        hub.notice = f"Local images: {len(packaged['images'])}. No images sent."
        return
    if inspect:
        hub.notice = safe_text(
            f"No image sent. {packaged['mimeType']} | "
            f"{packaged['width']}x{packaged['height']} | {packaged['bytes']} bytes. "
            f"Header only; pixels not decoded. Path: {packaged['path']}")
        return
    images = packaged['images'] if compare else [packaged]
    references = [f"[Image{(' ' + str(index)) if compare else ''}: {path} | {image['width']}x{image['height']} | {image['bytes']} bytes]"
                  for index, (path, image) in enumerate(zip(paths, images), 1)]
    summary = ' '.join(references) + ' ' + question
    hub.manager.send(name, ImagePrompt(question, images))
    hub._finish_submission(name, summary, 'You: ' + safe_text(summary), [('You', summary)],
                           f'Image submitted to {name}. Vision support depends on the selected model.')
