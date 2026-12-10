$ErrorActionPreference = 'Stop'
Set-Location 'C:\Users\mmeca\Downloads\BlockChainProject-main\BlockChainProject'
$env:BLOCKCHAIN_HOST = '127.0.0.1'
$env:BLOCKCHAIN_PORT = '8080'
$env:BLOCKCHAIN_PEER_PORT = '8080'
$env:BLOCKCHAIN_DATA_FILE = 'C:\Users\mmeca\Downloads\BlockChainProject-main\BlockChainProject\data\blockchain.json'
$env:BLOCKCHAIN_PEER_TOKEN = 'STRATE_LOCAL_P2P_2026'
$env:BLOCKCHAIN_PEERS = 'http://127.0.0.1:8081,http://127.0.0.1:8082'
py -m blockchain.server
