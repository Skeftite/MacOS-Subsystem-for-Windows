# Runs once inside Windows at first logon.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Start-Transcript -Path C:\msw-setup.log

# Sign in by itself at every start, so "msw --vm --gui" opens the desktop.
@SIGNIN@

# Network driver from the virtio-win CD.
foreach ($d in Get-PSDrive -PSProvider FileSystem) {
    $inf = Join-Path $d.Root 'NetKVM\w11\ARM64\netkvm.inf'
    if (Test-Path $inf) { pnputil /add-driver $inf /install; break }
}

# Wait for the network: OpenSSH is downloaded from Windows Update.
for ($i = 0; $i -lt 60; $i++) {
    if (Test-Connection -ComputerName download.windowsupdate.com -Count 1 -Quiet) { break }
    Start-Sleep -Seconds 2
}
for ($try = 1; $try -le 5; $try++) {
    try {
        Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
        break
    } catch {
        if ($try -eq 5) { throw }
        Start-Sleep -Seconds 20
    }
}

# Key-only SSH for the Mac.
$ssh = 'C:\ProgramData\ssh'
New-Item -ItemType Directory -Force $ssh | Out-Null
Set-Content -Path "$ssh\administrators_authorized_keys" -Value '@PUBKEY@' -Encoding ascii
icacls "$ssh\administrators_authorized_keys" /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' | Out-Null
Set-Service sshd -StartupType Automatic
Start-Service sshd
$conf = "$ssh\sshd_config"
$text = Get-Content $conf -Raw
Set-Content -Path $conf -Value ("PasswordAuthentication no`r`n" + $text) -Encoding ascii
Restart-Service sshd
if (-not (Get-NetFirewallRule -Name msw-ssh -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name msw-ssh -DisplayName 'MSW SSH' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -Profile Any | Out-Null
}

# Let the built-in WebDAV client use the Mac share. The share is plain HTTP,
# but the traffic never leaves this computer.
$dav = 'HKLM:\SYSTEM\CurrentControlSet\Services\WebClient\Parameters'
Set-ItemProperty $dav -Name BasicAuthLevel -Value 2 -Type DWord
Set-ItemProperty $dav -Name FileSizeLimitInBytes -Value 0xffffffff -Type DWord
Set-Service WebClient -StartupType Automatic
Restart-Service WebClient

# A headless VM should not go to sleep.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

Set-Content -Path C:\msw-ready -Value 'ok'
Stop-Transcript
