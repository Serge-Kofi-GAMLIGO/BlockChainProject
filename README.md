# STRATE

STRATE est un projet pédagogique qui met en œuvre une blockchain de démonstration orientée transactions financières. Le dépôt associe un moteur Python, une API HTTP et des interfaces web HTML, CSS et JavaScript.

> **Avertissement :** STRATE est un prototype pédagogique. Les soldes et crédits de démonstration n'ont aucune valeur monétaire. N'y utilisez pas de véritables fonds, mots de passe ou portefeuilles personnels, et ne publiez pas le serveur sur Internet.

## Fonctionnalités

- Chaîne de blocs avec hachage SHA-256, liens entre blocs, preuve de travail et vérification d'intégrité.
- Portefeuilles navigateur ECDSA P-256 et transactions signées; l'API vérifie les transactions avant leur admission.
- Mempool, suivi du solde et crédit faucet de démonstration soumis à la limite du serveur.
- Minage manuel depuis l'administration. Le simulateur ne mine pas automatiquement.
- Inscription et connexion, comptes SQLite et routes administratives protégées par rôle.
- Explorateur public et interfaces pour l'utilisateur et l'administration.
- Configuration de pairs et synchronisation pour les scénarios de démonstration multi-nœuds.
- Simulateur CLI qui crée des portefeuilles temporaires, signe les messages canoniques et n'accepte qu'un serveur local annonçant son mode isolé.

## Architecture

| Chemin | Rôle |
| --- | --- |
| `blockchain/block.py`, `blockchain/blockchain.py` | Blocs, chaîne, hachage et intégrité |
| `blockchain/transactions.py`, `blockchain/consensus.py` | Transactions, validation financière et consensus |
| `blockchain/server.py` | Serveur HTTP, API, authentification, administration et nœuds |
| `explorer.html`, `explorer.js` | Explorateur public |
| `user.html`, `user.js` | Espace portefeuille utilisateur |
| `admin*.html`, `admin*.js` | Shell et pages d'administration |
| `simulate_transactions.py` | Générateur CLI de transactions signées |
| `start_simulation.ps1`, `README_SIMULATION.md` | Démarrage et guide de l'environnement isolé |
| `tests/` | Tests Python et tests JavaScript ciblés |

### Pages administratives

Après connexion avec un compte administrateur, les pages disponibles sont :

| URL locale | Contenu |
| --- | --- |
| `/admin` | Tableau de bord |
| `/admin/blockchain` | Blocs et exploration |
| `/admin/transactions` | Transactions |
| `/admin/mempool` | Transactions en attente et action de minage manuel |
| `/admin/validation` | État et validation de la chaîne |
| `/admin/nodes` | Réseau et supervision des nœuds |
| `/admin/users` | Consultation des utilisateurs |

L'explorateur public est accessible sans connexion sur `/explorer`. Les accès administratifs sont contrôlés par le serveur; masquer un lien dans l'interface ne remplace pas ces contrôles.

## Installation sous Windows

Depuis PowerShell, placez-vous à la racine du dépôt puis créez l'environnement Python et installez le projet avec ses dépendances de test :

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Le projet demande Python 3.10 ou plus récent. La dépendance d'exécution principale est `cryptography`; l'extra `dev` installe `pytest`.

## Lancer le serveur normal

Dans PowerShell, à la racine du projet :

```powershell
.\.venv\Scripts\python.exe -m blockchain.server
```

Par défaut, le serveur écoute uniquement sur `http://127.0.0.1:8080`. Ouvrez :

- Explorateur : <http://127.0.0.1:8080/explorer>
- Espace utilisateur : <http://127.0.0.1:8080/user>
- Administration : <http://127.0.0.1:8080/admin>

Le serveur normal utilise par défaut le répertoire local `data/` pour la chaîne, la mempool et la base des comptes. Ces données ne font pas partie du code publié. **Le port 8080 n'est pas le serveur isolé de simulation** : ne dirigez pas le simulateur vers ce port et ne réutilisez pas de données ou de comptes personnels.

## Simulation isolée sur le port 8085

La simulation utilise un répertoire distinct, `%LOCALAPPDATA%\STRATE\simulation`, des fichiers séparés pour la chaîne, la mempool et les comptes, et désactive les pairs et l'inscription au coordinateur. Le serveur vérifie cette configuration et refuse une configuration de simulation qui utiliserait le port 8080 ou les données normales.

1. Dans un premier terminal PowerShell, depuis la racine du projet, démarrez l'instance isolée et laissez le terminal ouvert :

   ```powershell
   .\start_simulation.ps1
   ```

2. Dans un second terminal, vérifiez le mode avant toute simulation :

   ```powershell
   Invoke-RestMethod 'http://127.0.0.1:8085/api/simulation/status'
   ```

   La réponse doit indiquer `simulation : True`. Si le serveur n'est pas accessible ou si ce marqueur manque, ne lancez pas le simulateur.

3. Lancez une simulation, par exemple :

   ```powershell
   .\.venv\Scripts\python.exe simulate_transactions.py --count 10 --interval 1
   ```

   Pour l'aide et les options :

   ```powershell
   .\.venv\Scripts\python.exe simulate_transactions.py --help
   ```

   Les options disponibles incluent `--count`, `--interval`, `--wallets`, `--amount` et `--base-url`. L'URL par défaut est `http://127.0.0.1:8085`; le client exige une adresse locale, un port autre que 8080 et la confirmation de mode isolé du serveur. Les clés créées par le simulateur restent en mémoire et ne sont pas conservées entre les exécutions.

Pour miner les transactions simulées, connectez-vous à l'administration de **cette instance 8085** et utilisez l'action de minage de `/admin/mempool`. Le simulateur ne lance pas le minage.

Pour obtenir un compte administrateur dans l'instance isolée, créez d'abord un compte de démonstration via `http://127.0.0.1:8085/explorer`, puis utilisez le script avec l'adresse inscrite :

```powershell
.\start_simulation.ps1 -PromoteAdminEmail 'demo@strate.local'
```

Remplacez l'adresse par celle du compte créé. Cette opération vise la base de simulation configurée par le script; n'utilisez pas un mot de passe personnel. Le guide [README_SIMULATION.md](README_SIMULATION.md) décrit le processus complet, le financement, les pages et le dépannage.

**Ne confondez pas les deux instances :** 8080 est le serveur normal et 8085 l'environnement isolé du simulateur. Ne changez pas leurs fichiers de données pour les faire pointer l'un vers l'autre.

## Nœuds de démonstration

Le serveur accepte une configuration de pairs par variables d'environnement, notamment `BLOCKCHAIN_HOST`, `BLOCKCHAIN_PORT`, `BLOCKCHAIN_DATA_FILE` et `BLOCKCHAIN_PEERS`. Le script `start_three_nodes.ps1` suppose que les fichiers de données locaux des nœuds existent déjà et qu'un jeton P2P est défini dans l'environnement. Les données locales requises sont ignorées par Git : le script n'est donc pas un initialiseur automatique pour une nouvelle installation.

Les connexions P2P de démonstration ne doivent pas être exposées à un réseau public. Configurez les pairs et le jeton uniquement pour un réseau de test maîtrisé.

## Tests

Depuis la racine du projet :

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Les tests Python couvrent notamment les blocs, le hachage, le consensus, le serveur et le simulateur. Les tests JavaScript ciblés peuvent être lancés si Node.js est installé :

```powershell
node --test tests\auth-navigation.test.cjs tests\test_auth_navigation.js tests\test_admin_transactions.js tests\test_admin_validation.js
```

Ces commandes lancent les tests; leur présence ne garantit pas à elle seule que toutes les fonctionnalités ont été validées dans chaque environnement. Consultez le résultat de l'exécution pour connaître les tests réellement réussis.

## Précautions et limites

- Ce projet est une démonstration logicielle, pas une blockchain destinée à gérer des actifs financiers réels.
- Le crédit faucet et les soldes sont des unités de démonstration soumis aux règles du serveur; ils ne constituent pas des fonds.
- Le serveur normal écrit des données dans `data/`. Sauvegardez-les avant toute opération de développement qui pourrait les modifier.
- Les données de simulation persistent sous `%LOCALAPPDATA%\STRATE\simulation`; elles ne sont pas effacées automatiquement.
- Les entrées historiques sans signature peuvent être conservées pour compatibilité, mais ne sont pas utilisées pour créditer les soldes. Les nouvelles transactions soumises par l'API suivent la validation cryptographique active.
- Les interfaces et les mécanismes réseau sont fournis pour l'apprentissage et la démonstration. Ne les exposez pas publiquement sans une revue de sécurité et une configuration adaptée.
