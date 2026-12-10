# Démonstration isolée STRATE

Ce guide lance STRATE dans une instance locale séparée pour générer de vraies
transactions signées, les consulter, puis les miner manuellement. Il ne faut pas
utiliser le serveur normal ni ses fichiers de données pour cette démonstration.

## Prérequis

- Windows PowerShell.
- Python 3.10 ou plus récent, accessible avec `py`.
- Les dépendances du projet (`cryptography`). Depuis la racine du projet, si
  elles ne sont pas déjà installées :

  ```powershell
  py -m pip install -e .
  ```

Les tests isolés nécessitent aussi l’extra de développement :

```powershell
py -m pip install -e ".[dev]"
```

## 1. Démarrer l’instance isolée

Ouvrir un premier terminal PowerShell, aller à la racine du projet et démarrer
le serveur :

```powershell
Set-Location 'C:\Users\KNIGHTFF\Downloads\BlockChainProject-main (3)\BlockChainProject-main\BlockChainProject'
.\start_simulation.ps1
```

Laisser ce terminal ouvert. Le serveur de simulation écoute sur
`http://127.0.0.1:8085`. Le script utilise le répertoire
`$env:LOCALAPPDATA\STRATE\simulation`, avec des fichiers séparés pour la chaîne,
la mempool et les comptes. Il désactive les pairs P2P et l’inscription auprès
d’un coordinateur. Le port 8080 est interdit au serveur et au simulateur.

Dans un second terminal PowerShell, confirmer que le serveur annonce bien le
mode isolé avant toute simulation :

```powershell
Invoke-RestMethod 'http://127.0.0.1:8085/api/simulation/status'
```

La réponse doit contenir `simulation : True`. Si l’URL est inaccessible ou si
la valeur diffère, ne lancez pas le simulateur.

## 2. Créer un compte administrateur de démonstration

Ouvrir l’interface de cette même instance :

```powershell
Start-Process 'http://127.0.0.1:8085/explorer'
```

Dans l’interface, créer un compte avec une adresse e-mail de démonstration et
un mot de passe saisi uniquement dans le formulaire. L’inscription crée un
compte ordinaire. Une fois le compte créé, revenir au second terminal et
promouvoir uniquement cette adresse dans la base de simulation :

```powershell
.\start_simulation.ps1 -PromoteAdminEmail 'demo@strate.local'
```

Remplacer l’adresse par celle effectivement inscrite. Cette commande n’accepte
pas de mot de passe. Elle réutilise le chemin de base isolé configuré par le
script. Déconnectez-vous puis reconnectez-vous dans le navigateur, et ouvrez :

```powershell
Start-Process 'http://127.0.0.1:8085/admin'
```

Les comptes et le rôle administrateur créés de cette manière n’existent que
dans la base isolée. Ne réutilisez pas un mot de passe personnel.

## 3. Générer des transactions

Depuis un terminal PowerShell placé à la racine du projet, lancer par exemple :

```powershell
py simulate_transactions.py --count 10 --interval 1
```

Ou lancer la démonstration plus longue :

```powershell
py simulate_transactions.py --count 100 --interval 2
```

Options disponibles :

```powershell
py simulate_transactions.py --help
py simulate_transactions.py --count 20 --interval 0.5 --wallets 8 --amount 2.50
py simulate_transactions.py --base-url 'http://127.0.0.1:8085' --count 10
```

- `--count` : nombre de transferts à tenter (défaut : 10).
- `--interval` : pause entre les transferts (défaut : 1 seconde).
- `--wallets` : nombre de nouveaux portefeuilles dédiés (défaut : 5, minimum
  2).
- `--amount` : montant fixe en EUR (défaut : 1.00; plafond : 100 EUR).
- `--base-url` : serveur local; le programme exige le marqueur de simulation,
  `127.0.0.1` et un port explicite différent de 8080.

Le simulateur crée de nouvelles clés ECDSA P-256 en mémoire, obtient un crédit
du faucet pour ces adresses, prépare les transactions auprès du serveur et
signe les messages canoniques renvoyés par STRATE. Les signatures sont vérifiées
avant soumission. Les clés privées ne sont ni enregistrées ni réutilisées entre
deux exécutions.

Le bilan indique les portefeuilles créés, les crédits acceptés/rejetés, les
transactions créées et signées, acceptées, rejetées ou non effectuées faute de
fonds, ainsi que le nombre réel de transactions restant dans la mempool.
Chaque adresse ne peut recevoir qu’un crédit faucet limité à 100 EUR; le
simulateur n’invente aucun solde. Une réponse perdue après soumission est
signalée comme indéterminée et n’entraîne pas de nouvelle tentative automatique.

## 4. Consulter et miner manuellement

Les pages suivantes sont servies par l’instance isolée sur le port 8085 :

- `/admin` : tableau de bord et état du réseau.
- `/admin/transactions` : transactions en attente et transactions confirmées.
- `/admin/mempool` : transactions en attente et commande de minage.
- `/admin/blockchain` : blocs confirmés.
- `/admin/validation` : résultat de validation réel.
- `/admin/nodes` : nœud local, mode simulation et état P2P.
- `/admin/users` : comptes de la base isolée.

La page Transactions combine les transactions confirmées de l’explorateur avec
les entrées de la mempool renvoyées par `/api/state`. Les entrées en attente
n’ont pas encore d’identifiant de transaction, d’horodatage ni de bloc dans
l’API publique; ces cellules restent donc `—` au lieu d’inventer une valeur.
Après le minage et un rafraîchissement, ces transactions apparaissent comme
confirmées avec les informations fournies par les blocs.

Pour confirmer les transactions, ouvrir `/admin/mempool` avec la session
administrateur de l’instance isolée et cliquer sur **Miner la mempool**. Le
minage n’est jamais déclenché par le simulateur. Après le minage, actualiser les
pages Mempool, Transactions, Blockchain et Validation pour consulter l’état
réel du registre.

## 5. Données persistantes et exécutions répétées

Les données de simulation persistent sous
`$env:LOCALAPPDATA\STRATE\simulation`. Une nouvelle exécution conserve les
blocs, les comptes et les transactions déjà en attente, mais génère de nouveaux
portefeuilles et demande de nouveaux crédits faucet pour eux. Leurs clés
privées disparaissent à la fin du processus. Les transactions non minées
restent dans la mempool; sa limite serveur est de 1 000 entrées.

Aucune remise à zéro automatique n’est faite. Ne supprimez pas les fichiers de
ce répertoire si vous souhaitez conserver l’historique de démonstration. La
simulation est prévue pour un usage local de démonstration, pas pour des fonds
ou portefeuilles personnels.

## Dépannage

- **Le serveur ne démarre pas ou 8085 est occupé :** laissez le serveur normal
  sur 8080 intact. Vérifiez le processus qui détient le port avant toute action :

  ```powershell
  Get-NetTCPConnection -LocalPort 8085 -State Listen |
    Select-Object LocalAddress, LocalPort, OwningProcess
  ```

  N’arrêtez que le processus de simulation identifié; dans son terminal,
  `Ctrl+C` permet un arrêt normal.
- **Le simulateur refuse de démarrer :** vérifier la réponse de
  `/api/simulation/status` et l’URL `http://127.0.0.1:8085`. Le simulateur
  s’arrête sans soumettre de transaction si le marqueur n’est pas vrai.
- **Des transferts sont rejetés :** lire le motif affiché. Vérifier le nombre de
  crédits faucet acceptés, le montant demandé et la capacité restante de la
  mempool. Le programme ne contourne pas la validation du serveur.
- **L’administration refuse l’accès :** vérifier que le compte a été inscrit
  sur le port 8085, promu avec `-PromoteAdminEmail`, puis reconnecté dans le
  navigateur sur ce même port.
- **Le nombre en attente tombe à zéro :** c’est attendu après un minage réussi;
  les transactions doivent alors apparaître dans les pages Blockchain et
  Transactions après actualisation.

## Tests ciblés

Depuis la racine du projet, les tests du simulateur n’utilisent que des données
temporaires :

```powershell
py -m pytest -q tests/test_simulate_transactions.py
node --test tests/test_admin_transactions.js
```
