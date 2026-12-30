# Mettre Kado en ligne

Le code est prêt. Il reste à remplir les variables et à déployer, dans cet ordre : serveur, site, application.

## 1. Les variables du serveur

Sur Render : « Environment » du service `kado-fidelite-api`. Ailleurs : le fichier `.env`, copié depuis `.env.example`.

| Variable | Valeur à mettre | Sans elle |
|---|---|---|
| `DEBUG` | `false` | Le serveur montre ses erreurs internes |
| `SECRET_KEY` | 32 caractères au hasard ou plus | Le serveur ne démarre pas |
| `TICKET_SECRET` | Une autre valeur, aussi longue | Le serveur ne démarre pas |
| `DATABASE_URL` | Adresse de PostgreSQL | Le serveur ne démarre pas |
| `ALLOWED_HOSTS` | `api.votre-domaine` | Toutes les demandes sont refusées |
| `PUBLIC_URL` | `https://votre-domaine` | Les QR ouvrent une mauvaise adresse |
| `CORS_ORIGINS` | Vide si le site passe `/api` au serveur, sinon `https://votre-domaine` | Le site ne joint pas le serveur |
| `CACHE_URL` | `rediscache://…` dès qu'il y a plusieurs processus | Les limites d'appels sont faussées |
| `SMS_BACKEND` | `accounts.sms.HttpSms` | Aucun client ne peut entrer |
| `SMS_URL`, `SMS_AUTHORIZATION`, `SMS_BODY` | Données par votre fournisseur de SMS | Aucun client ne peut entrer |
| `EMAIL_URL`, `EMAIL_FROM` | Serveur d'envoi d'e-mails | Personne n'entre dans l'administration |
| `PUSH_PRIVATE_KEY`, `PUSH_CONTACT` | `manage.py rappels --creer-cle`, puis `mailto:contact@votre-domaine` | Pas de rappel sur le site. Le mobile n'en a pas besoin |

Créer un secret :

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**À changer sur Render avant d'ouvrir au public.** Pour un essai, `SMS_BACKEND=accounts.sms.ConsoleSms` et `EMAIL_URL=consolemail://` se règlent dans « Environment », car `render.yaml` ne les fixe pas. Ces deux valeurs écrivent les codes de connexion dans les journaux du serveur, au lieu de les envoyer. Toute personne qui lit ces journaux peut donc entrer dans un compte.

## 2. Essayer les SMS

```powershell
python manage.py essai_sms 6XXXXXXXX
```

La commande dit si le fournisseur a accepté. Vérifiez que le SMS arrive, sur MTN, Orange et Camtel.

## 3. Lancer le serveur

```powershell
python manage.py migrate
```

```powershell
python manage.py premier_admin --numero 6XXXXXXXX --email prenom@votre-domaine
```

Sur l'offre gratuite de Render, il n'y a pas de terminal. Ajoutez `PREMIER_ADMIN_NUMERO` et `PREMIER_ADMIN_EMAIL` dans « Environment », enregistrez : le compte est créé au redémarrage. Connectez-vous sur `/equipe`, puis effacez ces deux variables.

Démarrage : `gunicorn config.wsgi`. Vérification : `https://api.votre-domaine/health` répond.

Deux tâches à programmer : `manage.py rappels` chaque minute, `manage.py activite` chaque nuit. `render.yaml` ne les crée pas.

L'offre gratuite de Render convient à un essai. Elle s'endort sans visite et sa base est temporaire : prenez une offre payante, avec des sauvegardes, pour de vrais clients.

## 4. Le site

`npm ci`, puis `npm run build`. Servez le dossier `dist` et passez `/api` au serveur : le modèle est `nginx.conf.exemple`, et `render.yaml` le fait déjà. Le site et l'API doivent rester sous la même adresse, sinon la session ne tient pas.

## 5. L'application Android

Depuis `kado-mobile`, avec votre clé de signature dans `android/key.properties` :

```powershell
flutter build appbundle --release --obfuscate --split-debug-info=symboles --dart-define=KADO_API=https://votre-domaine
```

## 6. Dernier contrôle, avec deux vrais téléphones

D'abord, fermez les comptes d'essai : `COMPTES_ESSAI` à `false` dans `render.yaml`, puis poussez sur `main`.

1. Un client s'inscrit et reçoit son SMS.
2. La caisse affiche un code, le client le scanne : les points arrivent des deux côtés.
3. Le client ouvre un cadeau, la caisse le scanne et le remet.
4. Coupez le réseau du client, scannez, rétablissez : les points arrivent.

## 7. Les versions suivantes

Tout part de la branche `main`. À chaque `git push` sur `main`, GitHub lance les tests. S'ils réussissent :

| Dépôt | Ce qui se passe |
|---|---|
| `kado-backend` | Render publie le serveur et met la base à jour |
| `kado-web` | Render publie le site |
| `kado-mobile` | GitHub publie une release avec `Kado.apk` et `Kado-Demo.apk` |

Si un test échoue, rien n'est publié et la version en ligne reste en place. Poussez `kado-backend` en premier : le site et l'application comparent leurs contrats aux siens.

Pour revenir en arrière : dans Render, page du service, « Rollback » sur une version précédente. Render ne défait pas les changements de la base.
