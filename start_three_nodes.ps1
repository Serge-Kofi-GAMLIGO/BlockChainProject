$ErrorActionPreference = "Stop"
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Project

if ([string]::IsNullOrWhiteSpace($env:BLOCKCHAIN_PEER_TOKEN)) {
    throw "Définissez BLOCKCHAIN_PEER_TOKEN dans l’environnement avant de lancer les nœuds."
}

$Nodes = @(
    @{ Name="A"; Port=8080; Data="data\blockchain.json"; Peers="http://127.0.0.1:8081,http://127.0.0.1:8082" },
    @{ Name="B"; Port=8081; Data="data\node_b.json"; Peers="http://127.0.0.1:8080,http://127.0.0.1:8082" },
    @{ Name="C"; Port=8082; Data="data\node_c.json"; Peers="http://127.0.0.1:8080,http://127.0.0.1:8081" }
)

foreach ($Node in $Nodes) {
    $Port = [string]$Node.Port
    $Data = Join-Path $Project $Node.Data
    $Peers = $Node.Peers

    if (-not (Test-Path $Data)) {
        throw "Données absentes pour le nœud $($Node.Name) : $Data"
    }

    $Command = @"
Set-Location '$Project'
`$env:BLOCKCHAIN_HOST='127.0.0.1'
`$env:BLOCKCHAIN_PORT='$Port'
`$env:BLOCKCHAIN_PEER_PORT='$Port'
`$env:BLOCKCHAIN_DATA_FILE='$Data'
`$env:BLOCKCHAIN_PEERS='$Peers'
py -m blockchain.server
"@

    Start-Process powershell.exe -ArgumentList @(
        "-NoExit",
        "-Command",
        $Command
    )

    Write-Host "Nœud $($Node.Name) lancé sur $Port avec deux pairs configurés."
    Start-Sleep -Seconds 2
}

Write-Host "`nLes trois instances ont été démarrées."
