param([Parameter(Mandatory)][string]$Target,[Parameter(Mandatory)][string]$Key,[Parameter(Mandatory)][string]$HostKey,[switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$plink = 'C:\Program Files\PuTTY\plink.exe'
$verify = 'export PATH=/usr/sbin:/sbin:$PATH; uname -smr; systemctl is-active tailscaled; dpkg-query -W ppp nftables; sudo /usr/sbin/pppd --version; nft --version; dpkg -L ppp | grep -E "pppoe[.]so$"; ~/.local/share/multiwan-lab/env-arm3/bin/python -m pip check'
$command = $verify
if (!$CheckOnly) {
    $command = 'sudo env NEEDRESTART_MODE=l apt-get --no-remove --no-install-recommends install ppp nftables && (' + $verify + ')'
}
& $plink -ssh -batch -noagent -t -hostkey $HostKey -i $key $Target $command
exit $LASTEXITCODE

