from django.core.management.base import BaseCommand, CommandError
from rest_framework import serializers

from accounts.models import User
from accounts.views import CameroonPhoneField, TeamEmailField


class _Input(serializers.Serializer):
    phone = CameroonPhoneField()
    email = TeamEmailField()


class Command(BaseCommand):
    help = 'Donne le rôle de super administrateur à une première personne, qui se connectera par e-mail'

    def add_arguments(self, parser):
        parser.add_argument('--numero', required=True)
        parser.add_argument('--email', required=True)

    def handle(self, *args, numero, email, **options):
        data = _Input(data={'phone': numero, 'email': email})
        if not data.is_valid():
            raise CommandError('Numéro ou adresse e-mail incorrects.')
        phone, email = data.validated_data['phone'], data.validated_data['email']
        if User.objects.filter(admin_role=User.AdminRole.SUPER_ADMIN, email__isnull=False, is_active=True).exclude(phone=phone).exists():
            raise CommandError('Un super administrateur existe déjà : il donne les rôles depuis « Équipe et rôles ».')
        if User.objects.filter(email=email).exclude(phone=phone).exists():
            raise CommandError('Cette adresse sert déjà à une autre personne.')
        User.objects.update_or_create(phone=phone, defaults={'admin_role': User.AdminRole.SUPER_ADMIN, 'email': email})
        self.stdout.write(f'{email} peut se connecter sur /equipe.')
