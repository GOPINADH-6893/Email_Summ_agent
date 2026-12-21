$keyPath = Join-Path $env:USERPROFILE ".ssh\id_ed25519"
if (!(Test-Path $keyPath)) {
    Write-Error "SSH key not found at $keyPath"
    exit 1
}

Write-Host "Starting persistent Serveo tunnel (URL will be printed below)..." -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop." -ForegroundColor DarkGray

while ($true) {
    ssh -i $keyPath -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -R 80:127.0.0.1:8005 serveo.net
    Write-Host "Tunnel disconnected. Reconnecting in 5 seconds..." -ForegroundColor Yellow
    Start-Sleep -Seconds 5
}
