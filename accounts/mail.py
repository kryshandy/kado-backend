from django.core.mail.backends.base import BaseEmailBackend


class NotConfigured(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise RuntimeError('EMAIL_URL n’est pas configuré : choisir un serveur d’envoi avant la mise en service')
