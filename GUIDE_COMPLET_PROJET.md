# Guide complet du projet — STRATE / BlockChainProject

## 1. Présentation

Ce dépôt contient une application pédagogique de registre financier fondée sur une blockchain écrite en Python. Elle combine quatre éléments : un cœur de chaîne de blocs, des transactions signées par portefeuille, un serveur HTTP qui expose les fonctions et relie des nœuds entre eux, et un site web qui permet de consulter le registre et de créer des opérations.

Le but est de montrer comment un registre répliqué peut recevoir des transactions, vérifier leur authenticité et les soldes, regrouper les opérations dans un bloc miné, puis diffuser ce bloc à des pairs. Il s’agit d’une démonstration locale : les crédits de test ne sont pas de l’argent réel, et le projet n’implémente ni banque, ni réseau public, ni mécanisme économique réel.

## 2. Vocabulaire

- **Bloc** : enregistrement contenant un index, une date, des données, le hash précédent, son propre hash et un nonce.
- **Blockchain / chaîne** : suite ordonnée de blocs commençant par le bloc genesis. Chaque bloc référence le précédent.
- **Hash** : empreinte SHA-256 calculée sur le contenu canonique du bloc. Elle permet de détecter une modification.
- **Nonce / preuve de travail** : nombre que le mineur fait varier jusqu’à obtenir un hash ayant le nombre de zéros hexadécimaux requis en tête.
- **Transaction** : instruction signée indiquant un expéditeur, un destinataire, un montant, une devise et un type d’opération.
- **Mempool** : liste des transactions valides en attente d’inclusion dans un bloc.
- **Nœud** : processus serveur qui conserve une copie de la chaîne et peut communiquer avec des pairs.
- **Pair (peer)** : autre nœud configuré avec lequel un nœud diffuse des transactions et des blocs.
- **Portefeuille** : paire de clés cryptographiques. L’adresse est dérivée de la clé publique ; la clé privée permet de signer.

## 3. Utilisateurs, rôles et responsabilités

Les comptes ont un rôle `user` ou `admin`. Les nouvelles inscriptions reçoivent toujours `user` ; la promotion en administrateur est une opération locale réservée au terminal. Les rôles ne représentent pas d’autres permissions métier (conseiller bancaire, auditeur, etc.).

| Acteur | Ce qu’il fait | Limites / remarques |
| --- | --- | --- |
| Visiteur | Consulte la page d’accueil et le dashboard, l’état de la chaîne et les nœuds. | Aucun compte nécessaire pour la consultation. |
| Utilisateur inscrit | Crée un compte par e-mail et mot de passe, associe un portefeuille, signe des transactions et consulte son solde. | Le compte identifie l’utilisateur dans l’application ; les transactions sont autorisées par la clé privée du portefeuille. |
| Administrateur | Consulte la liste des comptes et peut déclencher le minage de démonstration. | Les routes correspondantes vérifient le rôle côté serveur ; les utilisateurs ne peuvent pas choisir ni modifier leur rôle. |
| Détenteur du portefeuille | Conserve le fichier de sauvegarde de portefeuille et signe les opérations dans le navigateur. | Le serveur ne reçoit pas la clé privée dans le processus normal de signature. Perdre la clé ou le fichier empêche de signer. |
| Opérateur de nœud | Démarre un serveur, choisit son port et son stockage, configure les pairs et surveille l’instance. | Peut être la même personne que l’utilisateur. Les nœuds locaux sont des processus, pas des comptes humains. |
| Pair P2P autorisé | Reçoit et relaie les transactions/blocs d’autres nœuds, et participe à la synchronisation. | Les routes entre pairs exigent le jeton partagé ; le coordinateur vérifie aussi les inscriptions réseau. |
| Mineur / opérateur qui mine | Déclenche le minage de la mempool avec `POST /api/mine`. | Dans cette démonstration, cette route est réservée à l’administrateur ; il n’y a ni récompense ni sélection de mineur distribuée. |

### Comptes et portefeuille

L’inscription requiert une adresse e-mail et un mot de passe de 10 à 256 caractères. Le mot de passe est stocké sous forme de dérivé avec sel dans la base SQLite locale, et non en clair. Une session HTTP est créée dans un cookie `HttpOnly`, `SameSite=Strict`, valable 30 jours. Une adresse de portefeuille ne peut être associée qu’à un compte.

La migration de la base `accounts.sqlite3` ajoute automatiquement le rôle `user` aux comptes existants, sans remplacer leurs portefeuilles ni leurs sessions. Pour promouvoir un compte déjà inscrit en administrateur, depuis le dossier du projet, exécuter `py -m blockchain.server promote-admin adresse@example.test`. Cette commande ne crée pas de compte et ne demande ni ne journalise de mot de passe. Le dernier administrateur ne peut pas être rétrogradé.

Le navigateur génère une clé ECDSA sur courbe P-256. L’adresse est le SHA-256 des octets de la clé publique. Le fichier `portefeuille-….json` téléchargé contient la clé privée en format JWK : il doit rester secret. Le site peut conserver une copie chiffrée localement avec un dérivé du mot de passe et une clé aléatoire, mais le fichier exporté est une sauvegarde sensible. La clé privée n’est pas une permission administrateur : elle autorise uniquement les opérations signées par l’adresse correspondante.

## 4. Architecture et organisation des fichiers

Le projet principal est le dossier `BlockChainProject/`. Le dossier `BlockChainProject_backup_20261114_223635/` situé à côté est une ancienne sauvegarde et ne reflète pas les fonctionnalités actuelles. Les anciens fichiers sous `BlockChainProject/backups/` sont également des instantanés historiques.

| Chemin | Fonction |
| --- | --- |
| `blockchain/block.py` | Modèle `Block`, calcul/contrôle du hash et sérialisation. |
| `blockchain/blockchain.py` | Classe `Blockchain`, genesis, ajout de blocs, validation et difficulté. |
| `blockchain/hashing.py` | JSON canonique, SHA-256 et contrôle du nombre de zéros requis. |
| `blockchain/mining.py` | Boucle de preuve de travail et calcul du travail d’une chaîne. |
| `blockchain/transactions.py` | Normalisation des opérations, signature ECDSA, vérification et rejeu des soldes. |
| `blockchain/consensus.py` | Validation des blocs entrants et choix d’une chaîne valide avec plus de travail cumulé. |
| `blockchain/server.py` | Serveur HTTP, API, sessions, persistance, mempool, P2P et synchronisation. |
| `index.html`, `home.css`, `home.js` | Page d’accueil du Groupe 20. |
| `dashboard.html`, `styles.css`, `app.js` | Tableau de bord de la chaîne, des transactions, des comptes et du réseau. |
| `explorer.html`, `explorer.js` | Explorateur public : statistiques, blocs, transactions, recherche et détails. |
| `assets/` | Illustrations et icônes de l’interface. |
| `launchers/start_node_A.ps1` … `start_node_C.ps1` | Commandes de lancement préconfigurées pour trois instances locales. |
| `start_three_nodes.ps1` | Lanceur PowerShell des trois nœuds (attend les fichiers de données associés). |
| `tests/` | Tests automatisés du cœur, du serveur, des transactions et du consensus. |
| `pyproject.toml` | Métadonnées Python, dépendance `cryptography` et configuration pytest. |

### Vue d’ensemble des échanges

```text
Navigateur (accueil / dashboard)
  ├─ compte, portefeuille, signature locale
  └─ HTTP /api/* ──> Serveur Python du nœud
                       ├─ blockchain.json      (chaîne persistée)
                       ├─ *.mempool.json       (opérations en attente)
                       ├─ accounts.sqlite3     (comptes et sessions)
                       └─ HTTP P2P ──> autres nœuds
```

Par défaut, les fichiers de données sont placés dans `BlockChainProject/data/`. Le chemin exact est déterminé par les variables d’environnement et le nom du fichier de chaîne. Chaque nœud doit employer un fichier de chaîne distinct et une mempool associée distincte. La base de comptes par défaut est un fichier SQLite voisin de la chaîne.

## 5. Fonctionnement de la chaîne

Au démarrage, le serveur charge la chaîne depuis son fichier JSON. Si aucune chaîne n’existe, il crée le bloc genesis. Un bloc ordinaire est ajouté à la suite, reprend le hash du dernier bloc et contient une charge utile JSON. Le hash couvre `index`, `timestamp`, `data`, `previous_hash` et `nonce`. La sérialisation trie les clés et utilise des séparateurs compacts afin que le même contenu donne la même empreinte.

La preuve de travail exige un hash commençant par un nombre configuré de zéros hexadécimaux. La difficulté par défaut est 2 ; le calendrier du serveur augmente la difficulté selon le nombre de transactions du bloc : une opération exige 2 zéros, deux en exigent 3 et trois ou plus en exigent 4. Les anciens blocs gardent leurs hashes. Toute modification des données invalide le hash ; toute modification d’un bloc brise aussi le lien des blocs suivants.

La vérification contrôle la structure, les hashes, les liens, la difficulté et la cohérence des opérations signées. `is_valid()` renvoie un booléen ; `validate()` fournit les anomalies. La chaîne gagnante n’est pas choisie uniquement par sa longueur : le mécanisme de synchronisation accepte une chaîne valide au même genesis dont le travail cumulé est supérieur.

## 6. Transactions et soldes

Les types d’opération d’interface et d’API sont `transfer` (transfert), `payment` (paiement), `refund` (remboursement), `deposit` (dépôt) et `withdrawal` (retrait). Dans ce registre de démonstration, chacun se traduit par un débit de l’expéditeur et un crédit du destinataire ; le libellé n’implique pas de flux bancaire externe. L’opération spéciale `faucet` crédite une seule fois 100 EUR de démonstration au portefeuille qui en fait la demande.

Les montants sont positifs, limités à deux décimales, et les devises sont des codes de trois lettres. Les soldes sont suivis par adresse et devise. L’expéditeur doit avoir un solde suffisant ; les transactions signées ne peuvent pas être rejouées. L’API et les nœuds rejouent les opérations dans leur ordre pour vérifier que les soldes restent valides.

Cycle normal d’une opération :

1. L’utilisateur connecté remplit le formulaire du dashboard.
2. Le navigateur appelle `POST /api/transactions/prepare` pour normaliser les champs et obtenir le message canonique à signer.
3. Le navigateur signe ce message avec la clé privée du portefeuille et envoie transaction, clé publique et signature à `POST /api/me/transactions`. Cette route requiert une session et vérifie que l’expéditeur est le portefeuille vérifié du compte.
4. Le nœud vérifie l’adresse dérivée de la clé, la signature, les doublons et les fonds disponibles, puis ajoute l’opération à la mempool persistée.
5. L’opération en attente est diffusée aux pairs configurés et autorisés.
6. Un administrateur déclenche `POST /api/mine`. Les transactions en attente sont réunies dans un bloc `transaction_batch`, le serveur mine le bloc, vérifie les soldes, écrit la chaîne, vide la mempool et diffuse le bloc.
7. Chaque pair valide le bloc reçu avant de l’ajouter à sa copie de chaîne.

La route `POST /api/transactions` reste disponible pour la diffusion publique de transactions déjà signées. L’association d’un portefeuille à un compte exige une preuve ECDSA liée à l’identifiant du compte et à l’adresse; la clé privée ne quitte pas le navigateur. Les anciennes associations sont marquées non vérifiées et doivent être prouvées avant l’accès aux API personnelles.

Les types de transaction peuvent aussi être enregistrés en blocs individuels par l’API Python bas niveau. Le parcours dashboard actuel utilise le lot et la mempool.

## 7. Réseau P2P et synchronisation

Chaque processus écoute sur son adresse et son port. `BLOCKCHAIN_PEERS` liste les URL des autres nœuds, séparées par des virgules. Les nœuds partagent `BLOCKCHAIN_PEER_TOKEN`; les requêtes P2P portent ce secret dans `X-Blockchain-Token`. La lecture de synchronisation `GET /api/state` utilise le même jeton et est limitée aux adresses IP de pairs configurés ; les lectures publiques reçoivent une projection filtrée. Une transaction se propage aux pairs, un bloc miné est diffusé et les pairs contrôlent la validité avant acceptation. Une synchronisation périodique (15 secondes) recherche une chaîne valide au travail supérieur ; la route locale `POST /api/sync` permet également de la lancer manuellement. Les mempools sont fusionnées après reconnexion en éliminant les opérations invalides ou déjà exécutées.

Un nœud peut avoir le rôle de coordinateur d’inscription du réseau. Lors de son démarrage, un nœud autre que le coordinateur peut enregistrer sa création auprès de celui-ci ; cet événement est ajouté comme bloc `node_created`. `/api/nodes` interroge les pairs configurés et expose leur état pour la vue réseau.

## 8. Interface web

- `/` ou `/index.html` affiche la page d’accueil ; le lien « Ouvrir le dashboard » mène au tableau de bord.
- `/dashboard` et `/dashboard.html` affichent l’observatoire principal ; `/map` est un alias. `/dashboard?view=graph` ouvre la vue graphique seule.
- `/explorer` ouvre l’explorateur public sans session ; les pages `/explorer/blocks/<numéro-ou-hash>` et `/explorer/transactions/<identifiant>` affichent les détails.
- L’explorateur consomme `/api/explorer/summary`, `/api/explorer/blocks`, `/api/explorer/transactions`, `/api/explorer/search` et `/api/explorer/nodes`. Les réponses publiques utilisent une liste blanche de champs ; les identifiants de transaction sont calculés pour l’affichage et la recherche, et ne sont pas inscrits dans la blockchain.
- Le dashboard présente l’état local, la validité, les métriques, la chaîne et ses opérations, la mempool, les pairs et un inspecteur de nœud. L’espace « Mon portefeuille » affiche les données filtrées par le backend à partir du compte de session, sans accepter d’adresse propriétaire depuis le navigateur.
- L’utilisateur peut créer un compte, créer/importer un portefeuille, demander le crédit de démonstration, enregistrer une transaction et miner la mempool.
- La clé privée demeure dans la mémoire du navigateur pendant son déverrouillage; le coffre conservé dans `localStorage` est chiffré avec le mot de passe du compte. Le fichier de sauvegarde téléchargé contient la clé en clair et doit être conservé hors ligne.
- Le thème clair/sombre et les compteurs de visite sont conservés dans le navigateur. Le navigateur peut demander la géolocalisation pour positionner les nœuds sur la carte ; la position n’est pas écrite dans la blockchain. Les tuiles de carte proviennent d’OpenStreetMap.
- Les clés cryptographiques Web Crypto fonctionnent sur `localhost` ou en HTTPS. Pour y accéder depuis un autre ordinateur, utiliser HTTPS pour le dashboard et le portefeuille.

## 9. Installation et premier démarrage (Windows PowerShell)

Ouvrir PowerShell dans le dossier du projet principal :

```powershell
Set-Location "C:\Users\mmeca\Downloads\BlockChainProject-main\BlockChainProject"
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Si PowerShell refuse l’activation du venv, on peut lancer directement son interpréteur sans modifier la politique système :

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Démarrer le serveur et laisser la fenêtre ouverte :

```powershell
python -m blockchain.server
```

Puis visiter `http://127.0.0.1:8080/` ou `http://127.0.0.1:8080/dashboard`. Arrêter le serveur avec `Ctrl+C`. Si le port 8080 est déjà occupé, choisir un port avant le lancement :

```powershell
$env:BLOCKCHAIN_PORT = "8090"
python -m blockchain.server
```

## 10. Lancer trois nœuds en local

Le moyen simple est d’ouvrir trois fenêtres PowerShell, une par script :

```powershell
Set-Location "C:\Users\mmeca\Downloads\BlockChainProject-main\BlockChainProject"
.\launchers\start_node_A.ps1
```

Dans les deux autres fenêtres, remplacer `A` par `B` et `C`. Les scripts prévoient les ports 8080, 8081 et 8082, un fichier JSON par nœud et les deux autres comme pairs. Le script agrégé `start_three_nodes.ps1` vérifie que les fichiers de données de ces nœuds existent déjà ; si c’est un premier lancement sans ces fichiers, démarrer chaque instance avec les scripts A/B/C ou employer la configuration manuelle ci-dessous.

Après démarrage, ouvrir `http://127.0.0.1:8080/dashboard`. Vérifier les API des trois instances :

```powershell
8080, 8081, 8082 | ForEach-Object {
    $port = $_
    $state = Invoke-RestMethod "http://127.0.0.1:$port/api/state"
    $nodes = Invoke-RestMethod "http://127.0.0.1:$port/api/nodes"
    [PSCustomObject]@{
        Port = $port
        Valid = $state.valid
        Blocs = $state.chain.Count
        P2P = $nodes.p2p_enabled
        Pairs = $nodes.configured_peer_count
    }
}
```

## 11. Configuration manuelle des nœuds

Pour une instance unique, la configuration par défaut est `127.0.0.1:8080`. Pour plusieurs instances, créer une fenêtre PowerShell distincte par nœud et adapter les valeurs. Exemple nœud A :

```powershell
$P = "C:\Users\mmeca\Downloads\BlockChainProject-main\BlockChainProject"
Set-Location $P
$env:PYTHONPATH = $P
$env:BLOCKCHAIN_HOST = "127.0.0.1"
$env:BLOCKCHAIN_PORT = "8080"
$env:BLOCKCHAIN_DATA_FILE = "$P\data\blockchain.json"
$env:BLOCKCHAIN_PEER_TOKEN = "choisir-un-secret-local"
$env:BLOCKCHAIN_PEERS = "http://127.0.0.1:8081,http://127.0.0.1:8082"
py -m blockchain.server
```

Pour B, utiliser le port `8081`, `data\node_b.json` et les pairs `8080,8082`. Pour C, utiliser `8082`, `data\node_c.json` et les pairs `8080,8081`. Dans chaque fenêtre, le jeton doit être identique. Les variables sont propres à la fenêtre PowerShell.

Pour un réseau local entre ordinateurs, configurer `BLOCKCHAIN_HOST="0.0.0.0"`, donner à chaque instance son port, son fichier de données, son `BLOCKCHAIN_NODE_ID` (URL HTTP annoncée et port du nœud), ses pairs et le même jeton. Définir `BLOCKCHAIN_COORDINATOR_URL` vers le coordinateur. Restreindre le pare-feu aux adresses et ports des pairs. Ne jamais exposer ces ports à Internet, ne pas réutiliser le jeton d’exemple, et ne pas envoyer de clé privée. La connexion navigateur pour les fonctions cryptographiques et la géolocalisation doit être HTTPS lorsqu’on sort de `localhost`.

Variables principales :

| Variable | Valeur par défaut / rôle |
| --- | --- |
| `BLOCKCHAIN_HOST` | `127.0.0.1`, adresse d’écoute du serveur. |
| `BLOCKCHAIN_PORT` | `8080`, port HTTP. |
| `BLOCKCHAIN_DATA_FILE` | Chemin de la chaîne JSON. |
| `BLOCKCHAIN_MEMPOOL_FILE` | Chemin de mempool JSON ; par défaut, dérivé du nom de la chaîne. |
| `BLOCKCHAIN_ACCOUNT_DB` | Chemin SQLite des comptes/sessions ; par défaut voisin de la chaîne. |
| `BLOCKCHAIN_PEERS` | URL HTTP des pairs, séparées par virgules. |
| `BLOCKCHAIN_PEER_TOKEN` | Secret commun requis pour les requêtes de pairs. |
| `BLOCKCHAIN_PEER_PORT` | Port annoncé pour le nœud, par défaut celui du serveur. |
| `BLOCKCHAIN_NODE_ID` | Identité URL HTTP annoncée du nœud. |
| `BLOCKCHAIN_COORDINATOR_URL` | URL du coordinateur, par défaut `http://127.0.0.1:8080`. |

## 12. API HTTP de référence

Toutes les réponses sont en JSON pour les routes API. Les montants et messages d’erreur sont validés par le serveur.

### Consultation (`GET`)

| Route | Description |
| --- | --- |
| `/api/health` | Contrôle simple : statut `ok`. |
| `/api/state` | Projection publique filtrée ; réponse complète de synchronisation réservée aux pairs configurés avec le jeton P2P valide. |
| `/api/accounts` | Soldes calculés à partir de la chaîne et des opérations en attente. |
| `/api/nodes` | État du nœud local, pairs configurés, liens et état P2P. |
| `/api/node-state?node_id=<URL>` | Projection filtrée de l’état du nœud local ou d’un pair configuré. |
| `/api/explorer/summary` | Compteurs publics, dernier bloc, difficulté et état de validation. |
| `/api/explorer/blocks?limit=<n>&before=<hauteur>` | Blocs publics paginés ; détail accessible par numéro ou hash. |
| `/api/explorer/transactions?limit=<n>&cursor=<bloc>:<position>` | Transactions publiques paginées avec identifiant calculé par l’explorateur. |
| `/api/explorer/transactions/<identifiant>` | Détail public d’une transaction indexée par l’explorateur. |
| `/api/explorer/search?q=<valeur>` | Recherche unifiée par hauteur/hash de bloc ou identifiant de transaction. |
| `/api/explorer/nodes` | Informations publiques limitées sur les nœuds, sans URL ni adresse réseau. |
| `/api/auth/me` | Utilisateur de la session courante, ou `null`. |
| `/api/wallet` | Adresse associée et état de vérification ; session requise. |
| `/api/me/summary` | Solde, compteurs et dernières opérations du portefeuille vérifié de la session. |
| `/api/me/transactions?limit=<n>&cursor=<offset>` | Historique paginé du seul portefeuille vérifié de la session. |
| `/api/me/transactions/<identifiant>` | Détail personnel d’une transaction liée au portefeuille de la session. |
| `/api/admin/users` | Liste minimale des comptes ; rôle administrateur requis. |

### Modifications (`POST`)

| Route | Description |
| --- | --- |
| `/api/auth/register` | Crée un compte avec `{ "email": "…", "password": "…" }`. |
| `/api/auth/login` | Ouvre une session avec les mêmes champs. |
| `/api/auth/logout` | Révoque la session courante. |
| `/api/wallet` | Associe `{ "address": "...", "public_key": "...", "proof": "..." }` après vérification de possession par signature ECDSA. |
| `/api/me/transactions` | Accepte une transaction signée de l’expéditeur correspondant au portefeuille vérifié de la session. |
| `/api/transactions/prepare` | Valide/normalise les champs et retourne le message canonique à signer. |
| `/api/transactions` | Vérifie et met une transaction signée dans la mempool ; la diffuse aux pairs. |
| `/api/mine` | Mine toutes les transactions en attente dans un bloc et vide la mempool ; rôle administrateur requis. |
| `/api/sync` | Lance la synchronisation depuis les pairs ; accès local uniquement. |
| `/api/nodes/register` | Enregistre la création d’un nœud auprès du coordinateur. |
| `/api/peer/transaction` | Réception P2P authentifiée d’une transaction. |
| `/api/peer/block` | Réception P2P authentifiée d’un bloc, avec validation complète. |

Dans le dashboard, il n’est généralement pas nécessaire d’appeler les routes de préparation ou de signature manuellement : le navigateur gère ces étapes.

Exemples de diagnostic PowerShell :

```powershell
Invoke-RestMethod "http://127.0.0.1:8080/api/health"
$s = Invoke-RestMethod "http://127.0.0.1:8080/api/state"
$s.valid
$s.errors
$s.chain.Count
Invoke-RestMethod "http://127.0.0.1:8080/api/nodes" | ConvertTo-Json -Depth 8
```

## 13. Tests et commandes de développement

Les dépendances de développement comprennent pytest. Depuis la racine de `BlockChainProject/` :

```powershell
python -m pip install -e ".[dev]"
pytest
pytest tests\test_blockchain.py
pytest tests\test_server.py
```

Les modules peuvent aussi être utilisés depuis Python :

```python
from blockchain import Blockchain

chain = Blockchain()
chain.add_transaction("0xAlice", "0xBob", 250.0)
print(chain.is_valid())
print(chain.to_dict())
```

Les commandes `Blockchain.add_transaction()` et la démo de l’API bas niveau ne remplacent pas la validation cryptographique du serveur : les transactions réellement destinées au portefeuille passent par la préparation, la signature et la vérification de `blockchain/transactions.py`.

## 14. Persistance et données locales

- **Chaîne** : JSON défini par `BLOCKCHAIN_DATA_FILE`, normalement `data/blockchain.json`.
- **Mempool** : JSON associé à la chaîne, ou chemin imposé par `BLOCKCHAIN_MEMPOOL_FILE`.
- **Comptes et sessions** : SQLite, par défaut `accounts.sqlite3` à côté du fichier de chaîne.
- **Portefeuille** : clé privée conservée côté navigateur et dans la sauvegarde JSON exportée par l’utilisateur.
- **Préférences d’interface** : stockage local du navigateur (thème, compteur d’activité et sauvegarde locale chiffrée du portefeuille).

Pour réinitialiser une démonstration, arrêter le serveur et archiver/supprimer les fichiers de données correspondants. Cela efface l’historique ou les comptes concernés ; ne le faire que si ces données de démonstration peuvent être perdues. Dans une configuration à trois nœuds, traiter les trois chaînes, les trois mempools et les bases SQLite séparément.

## 15. Dépannage

| Symptôme | Vérifications |
| --- | --- |
| Le dashboard indique « nœud indisponible » | Vérifier que le serveur tourne, l’URL/port, puis `GET /api/health`. |
| Le port est occupé | Arrêter l’ancienne fenêtre Python ou choisir `BLOCKCHAIN_PORT` différent. |
| `/api/state` marche mais `/api/nodes` retourne 404 | Un processus ancien sert le code ; arrêter ce processus et relancer le serveur depuis le dossier principal actuel. |
| Les pairs apparaissent hors ligne / P2P inactif | Vérifier `BLOCKCHAIN_PEERS`, le même jeton, les ports/adresses, le pare-feu et `/api/nodes`. |
| Transaction refusée | Contrôler la connexion et le portefeuille, l’adresse destinataire, le montant (deux décimales maximum), la devise, la signature et le solde. Le faucet n’accorde que 100 EUR une seule fois par portefeuille. |
| Le minage dit que la mempool est vide | Ajouter d’abord une transaction ; les demandes sont en attente jusqu’au minage. |
| Le navigateur ne peut pas générer/signer de clé | Utiliser `localhost` ou un site servi en HTTPS et un navigateur compatible Web Crypto. |
| Une chaîne ne se synchronise pas | Les pairs doivent être joignables et configurés ; la chaîne candidate doit être valide et avoir davantage de travail cumulé. |
| La carte ne montre pas la position | Autoriser la géolocalisation dans le navigateur, utiliser une origine sécurisée et permettre le chargement des tuiles cartographiques. |

## 16. Limites et précautions d’interprétation

Cette application est un prototype pédagogique local. L’authentification par compte et l’autorisation de paiement sont deux choses distinctes : les signatures de portefeuille protègent les transactions, tandis que le compte sert à retrouver l’adresse associée. Les montants de faucet sont des unités de démonstration. Les fonctions P2P reposent sur des URL HTTP et un secret partagé pour un environnement contrôlé ; ce dispositif n’est pas une architecture de production avec chiffrement de transport, certificats, gouvernance, haute disponibilité ou conformité financière. Les soldes sont recalculés en rejouant les transactions de la chaîne plutôt que gérés par un service bancaire.
