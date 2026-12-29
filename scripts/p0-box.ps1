param([Parameter(Mandatory)][string]$Target,[Parameter(Mandatory)][string]$UserName,[Parameter(Mandatory)][string]$Fingerprint)
$ErrorActionPreference = 'Stop'
$key = & 'C:/Program Files/Git/usr/bin/ssh-keyscan.exe' -T 6 -t ed25519 $Target
if (!$key) { throw 'No host key' }
$fp = $key | ssh-keygen -lf -
if (($fp -split ' ')[1] -cne $Fingerprint) { throw 'Host key mismatch' }
$tmp = New-TemporaryFile
try {
    $key | Set-Content $tmp -Encoding ascii
    $check = 'uname -sm; dpkg-query -W ppp nftables 2>&1; PATH=/usr/sbin:/sbin:$PATH; command -v nft pppd; free -h; uptime; if log=$(sudo -n dmesg 2>/dev/null); then echo "$log" | grep -Eic "oops|panic|paging request|usb.*reset|I/O error" | sed "s/^/kernel_matches=/"; else echo kernel_log=UNKNOWN; fi'
    $lines = ssh -o "UserKnownHostsFile=$($tmp.FullName)" -o StrictHostKeyChecking=yes -o ForwardAgent=no -o ClearAllForwardings=yes "$UserName@$Target" $check
    if ($LASTEXITCODE) { throw 'SSH failed' }
    $lines | Set-Content "$PSScriptRoot/../.demo-p0.txt" -Encoding utf8
    $lines
} finally { Remove-Item -LiteralPath $tmp.FullName }
