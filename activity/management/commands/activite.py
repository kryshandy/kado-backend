from django.core.management.base import BaseCommand

from activity.services import summarize


class Command(BaseCommand):
    help = 'Calcule les totaux d’activité par jour et efface les détails de plus de 180 jours. À programmer chaque nuit'

    def handle(self, *args, **options):
        self.stdout.write(f'Totaux à jour, {summarize()} ancien(s) événement(s) effacé(s)')
