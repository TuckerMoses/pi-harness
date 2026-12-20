"""Extract only named public SWE-Lancer tasks. Run inside the Nix build sandbox."""
import ast
import csv
import json
from pathlib import Path
import re
import sys


def prepare(source, destination, selected):
    csv.field_size_limit(4 << 20)
    seen = set()
    with source.open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream):
            name = row['question_id']
            if name not in selected:
                continue
            if name in seen or row['variant'] != 'swe_manager' or row['set'] != 'diamond':
                raise ValueError('unexpected manager task')
            seen.add(name)
            # CSV line breaks are escaped. Keep literal UTF-8 punctuation unchanged.
            document = {key: row[key].replace('\\n', '\n').replace('\\r', '\r')
                        for key in ('title', 'description', 'proposals')}
            options = [int(i) for i in re.findall(r'Proposal: (\d+):', document['proposals'])]
            answer = int(ast.literal_eval(row['manager_data'])['game']['correct_proposal']['id'])
            if options != list(range(len(options))) or len(options) < 2 or answer not in options:
                raise ValueError('invalid proposal labels')
            (destination / f'{name}.json').write_text(json.dumps(document, ensure_ascii=False))
            (destination / f'{name}.answer').write_text(str(answer))
    if seen != set(selected):
        raise ValueError('missing manager case')


if __name__ == '__main__':
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:])
