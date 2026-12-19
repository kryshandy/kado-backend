from django.core.management.base import BaseCommand, CommandError

from reminders.push import new_key, public_key
from reminders.services import send_due


class Command(BaseCommand):
    help = 'Envoie les rappels arrivés à leur heure vers le site installé. À programmer toutes les minutes'

    def add_arguments(self, parser):
        parser.add_argument('--creer-cle', action='store_true', help='Affiche une nouvelle valeur pour PUSH_PRIVATE_KEY')

    def handle(self, *args, creer_cle, **options):
        if creer_cle:
            self.stdout.write(new_key())
            return
        if not public_key():
            raise CommandError('PUSH_PRIVATE_KEY est vide : lancez « manage.py rappels --creer-cle »')
        self.stdout.write(f'{send_due()} client(s) prévenu(s)')
