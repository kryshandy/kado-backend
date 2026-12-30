# Contrats entre le serveur, le web et le mobile

Le backend possède ce dossier. Le web et le mobile en gardent une copie : **ne la modifiez jamais à la main**.

| Fichier | Contenu | Origine |
|---|---|---|
| `api.json` | Version, routes, codes d'erreur, listes de valeurs | Généré depuis le code Django |
| `reponses.json` | Vraies réponses du serveur, avec des données inventées | Enregistré par les tests Django |
| `regles.json` | Exemples de calcul des points | Écrit à la main |
| `rappels.json` | Quels rappels, à quelle heure, pour quelles cartes | Situations écrites à la main, résultats enregistrés par les tests Django puis relus |
| `passages.json` | Ce qu'on dit en passant près d'une boutique | Écrit à la main |
| `ticket-hors-ligne.json` | Exemple de QR signé, avec des clés de test publiques | Écrit à la main |
| `marque.json` | Couleurs, polices, arrondis, papier de chaque métier | Écrit à la main |

## Après un changement du serveur

Depuis `backend`, avec les trois dossiers côte à côte :

1. Si la forme d'une réponse change : `$env:KADO_ECRIRE_CONTRATS=1`, puis `python manage.py test tests.test_contracts tests.test_reminders`, puis `Remove-Item Env:KADO_ECRIRE_CONTRATS`.
2. `python manage.py contrats` met à jour `api.json` et les deux copies.
3. Lancer les tests des trois projets, corriger les écrans signalés.
4. Faire un commit dans chaque dépôt touché.

`python manage.py contrats --verifier` contrôle les copies sans rien modifier.

## Versions

Les trois projets portent le même numéro `X.Y` : `backend/config/__init__.py`, `web/package.json`, `mobile/pubspec.yaml`. Un changement qui casse les anciens écrans augmente `Y` partout. Le serveur se met en ligne en premier et garde l'ancienne route tant que d'anciennes applications l'utilisent.
