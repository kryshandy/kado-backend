from rest_framework_simplejwt.authentication import JWTAuthentication

TEAM = 'equipe'


class KadoAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        # L'administration ne s'ouvre qu'avec une connexion par e-mail. Le jeton porte l'adresse utilisée :
        # la changer, ou retirer le rôle, ferme donc les sessions déjà ouvertes.
        user.in_team_session = bool(user.admin_role and user.email and validated_token.get(TEAM) == user.email)
        return user
