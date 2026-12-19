import logging

logger = logging.getLogger('kado')


class ConsoleSms:
    """Développement : le message s'affiche dans le terminal du serveur."""

    def send(self, phone, text):
        logger.warning('SMS vers %s : %s', phone, text)


class NotConfigured:
    def send(self, phone, text):
        raise RuntimeError('SMS_BACKEND n’est pas configuré : choisir un fournisseur avant la mise en service')
