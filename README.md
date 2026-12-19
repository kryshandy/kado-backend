# Kado backend

Serveur Django. Une application par sujet : `accounts`, `merchants`, `loyalty` (règles), `ledger` (tickets, points, cadeaux), `offline` (appareils), `sharing` (partage), `partner` (API des logiciels de caisse), `backoffice` (équipe Kado).

Installation : [docs/mise-en-service.md](../docs/mise-en-service.md)

## Rester synchronisé

Les échanges entre les trois projets sont décrits dans [contrats/README.md](contrats/README.md). Les tests échouent dès qu’une route, un code ou une réponse ne correspond plus.
