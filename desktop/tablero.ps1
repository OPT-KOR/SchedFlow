# Abre el tablero en vivo de Jarvis (sin internet) en los monitores extra:
#   monitor 2 -> calendario, monitor 3 -> tareas. Con un solo monitor extra, abre ambas vistas juntas en él.
# Requiere que Jarvis (el servidor) ya esté corriendo. Uso:  powershell -ExecutionPolicy Bypass -File desktop\tablero.ps1
param([string]$Base = "http://127.0.0.1:8000")

Add-Type -AssemblyName System.Windows.Forms
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
          "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
          "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { Write-Error "No encontré Edge ni Chrome."; exit 1 }

try { Invoke-RestMethod "$Base/api/health" -TimeoutSec 3 | Out-Null }
catch { Write-Warning "Jarvis no responde en $Base; el tablero se conectará solo cuando arranque." }

$extra = [System.Windows.Forms.Screen]::AllScreens | Where-Object { -not $_.Primary } | Sort-Object { $_.Bounds.X }
$vistas = if ($extra.Count -ge 2) { @("calendario", "tareas") } else { @("ambos") }
$pantallas = if ($extra.Count -ge 1) { @($extra) } else { @([System.Windows.Forms.Screen]::PrimaryScreen) }

for ($i = 0; $i -lt $vistas.Count; $i++) {
    $b = $pantallas[$i].Bounds
    $perfil = Join-Path $env:TEMP "jarvis-tablero-$($vistas[$i])"     # perfil propio: así respeta la posición
    Start-Process $edge -ArgumentList @("--app=$Base/tablero/$($vistas[$i])", "--user-data-dir=`"$perfil`"",
        "--window-position=$($b.X),$($b.Y)", "--window-size=$($b.Width),$($b.Height)", "--start-fullscreen",
        "--no-first-run", "--disable-features=Translate")
}
Write-Host "Tablero abierto: $($vistas -join ', '). Cierra cada ventana con Alt+F4."
