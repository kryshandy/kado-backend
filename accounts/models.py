import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, phone, password=None, **extra):
        user = self.model(phone=phone, **extra)
        user.set_password(password)  # None : connexion par code SMS uniquement
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    """Une personne = un numéro. Être employé est un rattachement (merchants.Staff), pas un
    type de compte : une caissière peut donc aussi avoir ses propres cartes ailleurs."""

    class Sex(models.TextChoices):
        FEMALE = 'F'
        MALE = 'M'

    class AdminRole(models.TextChoices):
        SUPER_ADMIN = 'SUPER_ADMIN'
        COMPLIANCE = 'COMPLIANCE'
        SUPPORT = 'SUPPORT'
        FINANCE = 'FINANCE'
        READER = 'READER'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(max_length=16, unique=True)
    email = models.EmailField(unique=True, null=True)  # équipe Kado seulement, toujours en minuscules
    first_name = models.CharField(max_length=60, blank=True)
    last_name = models.CharField(max_length=60, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=1, choices=Sex, blank=True)
    admin_role = models.CharField(max_length=12, choices=AdminRole, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    in_team_session = False  # décidé à chaque demande par KadoAuthentication

    objects = UserManager()
    USERNAME_FIELD = 'phone'


class LoginCode(models.Model):
    target = models.CharField(max_length=254, db_index=True)  # numéro d'un client ou adresse d'un membre de l'équipe
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField()
