import logging

from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Prépare le serveur en ligne : base à jour, premier administrateur, comptes d’essai. En une fois, car il redémarre souvent'

    def handle(self, *args, **options):
        call_command('migrate', interactive=False)  # en échec, le serveur ne démarre pas : l'ancienne version reste en ligne
        for name, arguments in (('premier_admin', {'au_demarrage': True}), ('comptes_essai', {})):
            try:
                call_command(name, stdout=self.stdout, stderr=self.stderr, **arguments)
            except Exception:
                logging.getLogger('kado').exception('%s a échoué, le serveur démarre quand même', name)
