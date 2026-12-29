param([ValidatePattern('^[a-zA-Z_][a-zA-Z0-9_.-]*$')][Parameter(Mandatory)][string]$UserName,[Parameter(Mandatory)][string]$Target)
$ErrorActionPreference='Stop'
$report = Get-Content -Raw -Encoding UTF8 "$PSScriptRoot/preflight.py" | ssh -o StrictHostKeyChecking=yes -o ForwardAgent=no -o ClearAllForwardings=yes -o ConnectTimeout=8 "$UserName@$Target" 'python3 -B - --p0'
$rc = $LASTEXITCODE
if ($rc -notin 0,1,2 -or !$report) { throw "SSH or Python failed: $rc" }
$data = ($report -join [Environment]::NewLine) | ConvertFrom-Json
if (!$data.p0 -or !$data.checks.arch.value) { throw 'Incomplete P0 report' }
$report | Set-Content -Encoding utf8 "$PSScriptRoot/../.p0-x86.json"
Write-Host "Saved .p0-x86.json: $($data.checks.arch.value) $($data.p0)"
