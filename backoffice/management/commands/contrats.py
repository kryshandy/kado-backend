from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from common.contracts import FOLDER, build, dump

CLIENTS = ('web', 'mobile')


class Command(BaseCommand):
    help = 'Met à jour contrats/api.json, puis copie le dossier contrats dans le web et le mobile'

    def add_arguments(self, parser):
        parser.add_argument('--verifier', action='store_true', help='Ne modifie rien ; échoue si un projet est en retard')

    def handle(self, *args, verifier, **options):
        expected = {p.name: p.read_text('utf-8') for p in FOLDER.iterdir()} | {'api.json': dump(build())}
        late = []
        for folder in [FOLDER, *self._clients()]:
            found = {p.name: p.read_text('utf-8') for p in folder.iterdir()} if folder.exists() else {}
            for name in sorted(expected.keys() | found.keys()):
                if expected.get(name) == found.get(name):
                    continue
                late.append(f'{folder.parent.name}/contrats/{name}')
                if verifier:
                    continue
                folder.mkdir(exist_ok=True)
                if name in expected:
                    (folder / name).write_text(expected[name], 'utf-8', newline='\n')
                else:
                    (folder / name).unlink()
        if late and verifier:
            raise CommandError('Contrats différents : ' + ', '.join(late) + '. Lancez « manage.py contrats ».')
        self.stdout.write('Mis à jour : ' + ', '.join(late) if late else 'Les contrats sont identiques partout.')

    def _clients(self):
        """Les projets voisins présents sur cet ordinateur. Absents, on le dit : rien n'est vérifié en silence."""
        for name in CLIENTS:
            folder = settings.BASE_DIR.parent / name
            if folder.exists():
                yield folder / 'contrats'
            else:
                self.stderr.write(f'{folder} est absent : non vérifié.')
