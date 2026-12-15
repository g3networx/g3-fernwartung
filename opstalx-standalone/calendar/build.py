"""Package the Outlook web add-in and Thunderbird extension without credentials."""

import argparse
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image


ROOT = Path(__file__).parent


def build(output, portal, talx, lab=False):
    for origin in (portal, talx):
        parts = urlsplit(origin)
        if (not re.fullmatch(r'[a-zA-Z0-9.:-]+', parts.netloc) or parts.path or parts.query or parts.fragment
                or not (parts.scheme == 'https' or lab and parts.scheme == 'http' and parts.hostname == '127.0.0.1')):
            raise ValueError(f'Unsupported origin: {origin}')
    outlook = output / 'outlook'
    outlook.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / 'outlook').iterdir():
        (outlook / source.name).write_text(configure(source, portal, talx), encoding='utf-8')
    shared = ROOT / 'web' / 'meeting.mjs'
    (outlook / shared.name).write_bytes(shared.read_bytes())
    artwork = ROOT.parent / 'android/app/src/main/res/drawable-nodpi/opstalx.png'
    with Image.open(artwork) as icon:
        for size in (16, 32, 64, 80, 128):
            scaled = icon.convert('RGBA')
            scaled.thumbnail((size, size), Image.Resampling.LANCZOS)
            canvas = Image.new('RGBA', (size, size))
            canvas.paste(scaled, ((size-scaled.width)//2, (size-scaled.height)//2))
            canvas.save(outlook / f'icon-{size}.png')
    with ZipFile(output / 'OpsTalX-Kalender-Outlook.zip', 'w', ZIP_DEFLATED) as bundle:
        for source in outlook.iterdir():
            bundle.write(source, source.name)
    with ZipFile(output / 'OpsTalX-Kalender-Thunderbird.xpi', 'w', ZIP_DEFLATED) as bundle:
        for source in (ROOT / 'thunderbird').iterdir():
            bundle.writestr(source.name, configure(source, portal, talx))
        bundle.write(shared, shared.name)


def configure(source, portal, talx):
    text = source.read_text(encoding='utf-8')
    # WebExtension match patterns accept a host, but no port. The listener
    # checks the full origin (including the port) before it accepts a result.
    pattern = f'{urlsplit(portal).scheme}://{urlsplit(portal).hostname}/opstalx/calendar/planner*'
    return (text.replace('https://linx.g3nx.net/opstalx/calendar/planner*', pattern)
                .replace('https://linx.g3nx.net', portal).replace('https://talx.opslinx.de', talx))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--portal', default='https://linx.g3nx.net')
    parser.add_argument('--talx', default='https://talx.opslinx.de')
    parser.add_argument('--lab', action='store_true')
    args = parser.parse_args()
    build(args.output, args.portal, args.talx, args.lab)
