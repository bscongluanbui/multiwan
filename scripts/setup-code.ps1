$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $code = docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml exec -T web cat /srv/keys/setup.token
    if ($LASTEXITCODE -ne 0 -or !$code) { throw 'Check container status or use your existing admin account.' }
    Set-Clipboard -Value $code.Trim()
    Write-Output 'Setup code copied. Paste into the setup field on localhost only.'
} finally {
    Remove-Variable code -ErrorAction SilentlyContinue
    Pop-Location
}
