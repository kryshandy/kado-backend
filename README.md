# Kado backend

Serveur de Kado : connexion, règles de fidélité, points, cadeaux, ventes sans réseau, administration, et API pour les logiciels de caisse.

Django 5.2, Django REST Framework, PostgreSQL. Les autres projets : [kado-web](https://github.com/kryshandy/kado-web) et [kado-mobile](https://github.com/kryshandy/kado-mobile).

## Installer

Il faut Python 3.12 ou plus récent et PostgreSQL 16 ou plus récent.

Créez la base, avec votre mot de passe à la place de l'exemple :

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -c "CREATE ROLE kado LOGIN CREATEDB PASSWORD 'votre-mot-de-passe'" -c "CREATE DATABASE kado OWNER kado"
```

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

Copiez `.env.example` en `.env`, puis remplissez-le (voir « Réglages »).

```powershell
.venv\Scripts\python manage.py migrate
```

```powershell
.venv\Scripts\python manage.py seed_demo
```

```powershell
.venv\Scripts\python manage.py runserver 0.0.0.0:8000
```

`http://localhost:8000/health` doit répondre `{"status": "up"}`.

`seed_demo` crée des données inventées : commerçant `6 90 00 00 01`, client `6 90 00 00 02`, équipe Kado `equipe@kado.test` sur `/equipe`. Le code de connexion s'affiche dans la fenêtre du serveur.

### Comptes d'essai en ligne

Avec `COMPTES_ESSAI=true`, `manage.py comptes_essai` crée un compte par rôle. Le code est fixe et s'affiche dans les journaux au démarrage : il dépend du secret du serveur et n'est écrit nulle part dans ce dépôt.

| Numéro | Rôle |
|---|---|
| 600 000 001 | Cliente avec des cartes et un cadeau |
| 600 000 002 | Caissière |
| 600 000 003 | Propriétaire de deux établissements, gérant d'un second commerce |
| 600 000 004 | Gérante |
| 600 000 005 | Chef de caisse |
| 600 000 006 | Propriétaire, offre gratuite |
| 600 000 007 | Propriétaire d'un commerce en attente |
| 600 000 008 | Propriétaire d'un commerce suspendu |
| 600 000 009 | Client sans carte |
| 600 000 200 à 999 | Libres, pour essayer une inscription |

Équipe Kado, sur `/equipe` : `chef`, `conformite`, `support`, `finance` et `lecture`, suivis de `@essai.kado.test`. Trois codes au plus par compte en 15 minutes, comme pour tout le monde.

## Réglages

| Variable | Rôle |
|---|---|
| `SECRET_KEY` | Signe les sessions. 32 caractères au moins |
| `TICKET_SECRET` | Chiffre les QR. 32 caractères au moins, différent de `SECRET_KEY` |
| `TICKET_SECRET_PREVIOUS` | Ancienne clé des QR, acceptée pendant un changement |
| `DATABASE_URL` | Connexion à PostgreSQL |
| `DEBUG` | `true` sur votre ordinateur, `false` en ligne |
| `COMPTES_ESSAI` | `true` : crée des comptes d'essai en ligne, voir plus bas. `false` ou absent : les ferme |
| `ALLOWED_HOSTS` | Adresses du serveur |
| `CORS_ORIGINS` | Sites autorisés à appeler l'API depuis une autre adresse |
| `PUBLIC_URL` | Adresse du site, écrite dans les QR |
| `NUM_PROXIES` | Nombre de relais devant Django. Un mauvais chiffre fausse les limites d'appels |
| `CACHE_URL` | Redis, obligatoire dès qu'il y a plusieurs processus |
| `SMS_BACKEND` | En ligne : `accounts.sms.HttpSms`. Sans lui, aucun code ne part |
| `SMS_URL`, `SMS_AUTHORIZATION`, `SMS_HEADERS`, `SMS_BODY`, `SMS_FORMAT` | Adresse, clé et message du fournisseur de SMS. Exemples dans `.env.example` |
| `EMAIL_URL`, `EMAIL_FROM` | Serveur et adresse d'envoi des codes de l'équipe Kado. En ligne et vide : personne n'entre dans l'administration |
| `PUSH_PRIVATE_KEY` | Signe les rappels du site. Se crée avec `manage.py rappels --creer-cle`. Vide : pas de rappel sur le site |
| `PUSH_CONTACT` | Adresse de contact donnée aux services de notification |

Le fichier `.env` n'entre jamais dans Git.

## Où se trouve quoi

| Dossier | Contenu |
|---|---|
| `config` | Réglages, liste des routes, numéro de version |
| `common` | QR chiffrés (`tokens.py`), messages d'erreur (`errors.py`), contrats (`contracts.py`) |
| `accounts` | Comptes, codes SMS, suppression d'un compte |
| `merchants` | Commerces, magasins, employés et leurs droits (`access.py`) |
| `loyalty` | Forme d'une règle (`definition.py`), calcul pur (`rules.py`), application à un achat (`engine.py`) |
| `ledger` | Tickets, points, cadeaux, annulations |
| `offline` | Appareils autorisés, ventes faites sans réseau |
| `sharing` | Ce que le client accepte de montrer |
| `reminders` | Réglages des rappels, choix du message (`rules.py`), envoi chiffré aux navigateurs (`push.py`), commande `rappels` |
| `activity` | Ouvertures, rappels et passages des clients qui l'acceptent, totaux, commande `activite` |
| `partner` | API des logiciels de caisse, clés, import de fichier |
| `backoffice` | Équipe Kado, alertes, journal, commandes `contrats` et `seed_demo` |
| `contrats` | Ce que le web et le mobile attendent du serveur |
| `tests` | Un fichier par sujet |

## Règles à ne jamais casser

1. **Un ticket donne des points une fois.** Tout crédit passe par `credit_ticket`, qui verrouille le ticket.
2. **Le passé ne se modifie pas.** Achats, écritures, consentements et journal sont en ajout seul, gardés par un déclencheur PostgreSQL. Une erreur se corrige par une écriture inverse.
3. **Une règle publiée ne change pas.** On publie une nouvelle version.
4. **Un seul endroit décide de ce qu'une boutique voit d'un client** : `visible_profile`, dans `sharing/services.py`.
5. **Le commerce vient de la base**, jamais de la seule demande : `current_staff`, dans `merchants/access.py`.
6. **La position d'un client n'entre jamais ici.** Seuls les magasins ont une position.
7. **Pas d'activité sans accord, pas de chiffre sur moins de 5 clients.** Tout passe par `activity/services.py`.
8. **Une route est fermée par défaut.** L'ouvrir au public se demande explicitement.

## Tester

```powershell
.venv\Scripts\python manage.py test
```

Les tests utilisent une vraie base PostgreSQL, dont un essai avec plusieurs scans simultanés du même ticket.

Pour contrôler les trois projets d'un coup, quand ils sont côte à côte :

```powershell
powershell -ExecutionPolicy Bypass -File verifier.ps1
```

## Rester synchronisé avec le web et le mobile

Ce projet possède les contrats. Après tout changement de route, de code d'erreur, de liste de valeurs ou de réponse, suivez [contrats/README.md](contrats/README.md). La commande à retenir :

```powershell
.venv\Scripts\python manage.py contrats
```

## Mettre en ligne

La liste complète des variables et des contrôles est dans [MISE-EN-LIGNE.md](MISE-EN-LIGNE.md). En résumé :

1. Serveur Linux avec PostgreSQL, Redis et nginx. Le modèle nginx est dans `kado-web`, fichier `nginx.conf.exemple`.
2. Dans `.env` : `DEBUG=false`, des secrets neufs, `ALLOWED_HOSTS`, `PUBLIC_URL` en https, `CACHE_URL`, `EMAIL_URL`, `EMAIL_FROM`.
3. Remplir les variables `SMS_…` avec l'adresse et la clé du fournisseur de SMS, puis envoyer un essai : `python manage.py essai_sms 6XXXXXXXX`.
4. `python manage.py migrate`, puis `gunicorn config.wsgi`.
5. Créer le premier administrateur : `python manage.py premier_admin --numero 6XXXXXXXX --email prenom@votre-domaine`.
6. Programmer `manage.py rappels` chaque minute et `manage.py activite` chaque nuit.
7. Ne jamais lancer `seed_demo` : la commande refuse de toute façon hors développement.
8. Programmer une sauvegarde chiffrée chaque jour, et essayer de la restaurer.

Le serveur se met en ligne **avant** le web et le mobile.

## Commits

Une phrase qui commence par un verbe au présent : « Ajoute… », « Corrige… », « Documente… ». Un sujet par commit. Un changement de contrat donne un commit dans chaque dépôt touché.
