"""Display trusted, shipped documentation without starting a provider."""
from companion_cli.runtime_paths import resource_path

TOPICS = (
    'getting-started', 'cli-reference', 'user-guide', 'configuration',
    'agent-tools', 'api-workflows', 'creative-apps', 'youtube',
    'provider-compatibility', 'provider-verification', 'troubleshooting', 'developer-guide',
)
MAX_BYTES = 128 * 1024


def read_topic(topic):
    if topic not in TOPICS:
        raise ValueError('Unknown manual topic. Use /manual to list topics.')
    path = resource_path(f'docs/manual/{topic}.md')
    try:
        with path.open('rb') as source:
            data = source.read(MAX_BYTES + 1)
    except OSError as error:
        raise ValueError('Shipped manual is unavailable; update or reinstall Cof-Ai.') from error
    if len(data) > MAX_BYTES:
        raise ValueError('Manual topic exceeds the display limit; open the shipped documentation separately.')
    return data.decode('utf-8')


def command(hub, args):
    if len(args) > 1:
        raise ValueError('Use /manual [TOPIC]')
    if not args:
        hub._show_list('Manual topics', ['/manual ' + topic for topic in TOPICS])
        return
    topic = args[0].casefold()
    hub._show_list('Manual: ' + topic, [read_topic(topic)])
