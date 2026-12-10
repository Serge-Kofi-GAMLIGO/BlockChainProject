param(
    [string]$PromoteAdminEmail
)

$ErrorActionPreference = "Stop"

$ProjectRoot = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    throw "LOCALAPPDATA est indisponible; le stockage isolé ne peut pas être configuré."
}

$SimulationData = Join-Path $env:LOCALAPPDATA "STRATE\simulation"
New-Item -ItemType Directory -Force -Path $SimulationData | Out-Null

$env:BLOCKCHAIN_SIMULATION_MODE = "1"
$env:BLOCKCHAIN_SIMULATION_DATA_DIR = $SimulationData
$env:BLOCKCHAIN_HOST = "127.0.0.1"
$env:BLOCKCHAIN_PORT = "8085"
$env:BLOCKCHAIN_PEER_PORT = "8085"
$env:BLOCKCHAIN_DATA_FILE = Join-Path $SimulationData "blockchain.json"
$env:BLOCKCHAIN_MEMPOOL_FILE = Join-Path $SimulationData "mempool.json"
$env:BLOCKCHAIN_ACCOUNT_DB = Join-Path $SimulationData "accounts.sqlite3"
$env:BLOCKCHAIN_NODE_ID = "http://127.0.0.1:8085"
$env:BLOCKCHAIN_COORDINATOR_URL = "http://127.0.0.1:8085"
$env:BLOCKCHAIN_PEERS = ""
$env:BLOCKCHAIN_PEER_TOKEN = ""

Set-Location $ProjectRoot
Write-Host "Serveur STRATE isolé : http://127.0.0.1:8085"
Write-Host "Données de simulation : $SimulationData"
Write-Host "Aucun pair P2P ni coordinateur ne sera contacté."

if ($PSBoundParameters.ContainsKey("PromoteAdminEmail")) {
    if ([string]::IsNullOrWhiteSpace($PromoteAdminEmail)) {
        throw "Indiquez l’adresse e-mail du compte déjà inscrit dans l’instance de simulation."
    }
    Write-Host "Promotion du compte dans la base isolée : $PromoteAdminEmail"
    py -m blockchain.server promote-admin $PromoteAdminEmail
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
    return
}

Write-Host "Laissez ce terminal ouvert; dans un second terminal, lancez :"
Write-Host "  py simulate_transactions.py --count 100 --interval 2"

py -m blockchain.server
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
