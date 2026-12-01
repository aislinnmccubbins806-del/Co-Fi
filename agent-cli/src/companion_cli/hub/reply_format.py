"""Display-only Markdown accents; source characters and cell counts stay intact."""
import re


def style_reply(line, *, code=False):
    # Caller passes sanitized, cell-clipped text. Never interpret provider ANSI.
    if code or line.lstrip().startswith(('```', '~~~')):
        return '\x1b[36m' + line + '\x1b[0m'
    if re.match(r'\s*(?:Agent: )?#{1,6} ', line):
        return '\x1b[1;36m' + line + '\x1b[0m'
    if line.lstrip().startswith('> '):
        return '\x1b[2m' + line + '\x1b[0m'
    return re.sub(r'(\*\*[^*\n]+\*\*|`[^`\n]+`)',
                  lambda m: '\x1b[' + ('1' if m[0].startswith('**') else '36') + 'm' + m[0] + '\x1b[0m', line)
