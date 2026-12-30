from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils.module_loading import import_string


class Command(BaseCommand):
    help = 'Envoie un vrai SMS d’essai avec les réglages du .env.'

    def add_arguments(self, parser):
        parser.add_argument('numero', help='9 chiffres, par exemple 691234567')

    def handle(self, numero, **options):
        import_string(settings.SMS_BACKEND)().send(f'+237{numero[-9:]}', 'Essai Kado : les SMS fonctionnent.')
        self.stdout.write('Accepté par le fournisseur. Vérifiez que le SMS arrive sur le téléphone.')
