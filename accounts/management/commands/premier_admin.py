import os

from django.core.management.base import BaseCommand, CommandError
from rest_framework import serializers

from accounts.essai import TEAM_DOMAIN
from accounts.models import User
from accounts.views import CameroonPhoneField, TeamEmailField


class _Input(serializers.Serializer):
    phone = CameroonPhoneField()
    email = TeamEmailField()


class Command(BaseCommand):
    help = 'Donne le rôle de super administrateur à une première personne, qui se connectera par e-mail'

    def add_arguments(self, parser):
        parser.add_argument('--numero')
        parser.add_argument('--email')
        parser.add_argument('--au-demarrage', action='store_true', help='Lit PREMIER_ADMIN_NUMERO et PREMIER_ADMIN_EMAIL, sans jamais empêcher le serveur de démarrer')

    def handle(self, *args, numero, email, au_demarrage, **options):
        if not au_demarrage:
            return self._create(numero, email)
        numero, email = os.environ.get('PREMIER_ADMIN_NUMERO'), os.environ.get('PREMIER_ADMIN_EMAIL')
        if numero and email:  # l'offre gratuite de Render n'a pas de terminal
            try:
                self._create(numero, email)
            except CommandError as refused:
                self.stderr.write(f'Premier administrateur : {refused}')

    def _create(self, numero, email):
        data = _Input(data={'phone': numero, 'email': email})
        if not data.is_valid():
            raise CommandError('Numéro ou adresse e-mail incorrects.')
        phone, email = data.validated_data['phone'], data.validated_data['email']
        if User.objects.filter(admin_role=User.AdminRole.SUPER_ADMIN, email__isnull=False, is_active=True).exclude(phone=phone).exclude(email__endswith=TEAM_DOMAIN).exists():
            raise CommandError('Un super administrateur existe déjà : il donne les rôles depuis « Équipe et rôles ».')
        if User.objects.filter(email=email).exclude(phone=phone).exists():
            raise CommandError('Cette adresse sert déjà à une autre personne.')
        if User.objects.filter(phone=phone, is_active=False).exists():
            raise CommandError('Ce compte est bloqué : il ne pourrait pas se connecter. Choisissez un autre numéro.')
        User.objects.update_or_create(phone=phone, defaults={'admin_role': User.AdminRole.SUPER_ADMIN, 'email': email})
        self.stdout.write('Premier administrateur prêt : il se connecte par e-mail sur /equipe.')
