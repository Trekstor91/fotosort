# Signiert eine Datei (Authenticode, SHA-256, mit Zeitstempel) mit dem selbstsignierten FotoSortierer-Zertifikat.
# Aufruf:  pwsh packaging\windows\sign.ps1 "Pfad\zur\Datei.exe"
# Erwartet:  FOTOSORT_SIGN_PFX_FILE (Pfad zur .pfx-Datei) und FOTOSORT_SIGN_PASSWORD (Passwort der .pfx).
# Wird auch von Inno Setup aufgerufen (Installer und Deinstallationsprogramm), siehe FotoSortierer.iss.
param([Parameter(Mandatory = $true)][string]$Datei)
$ErrorActionPreference = "Stop"

$pfx = $env:FOTOSORT_SIGN_PFX_FILE
if (-not $pfx -or -not (Test-Path $pfx)) { throw "FOTOSORT_SIGN_PFX_FILE fehlt oder zeigt auf keine Datei." }
if (-not $env:FOTOSORT_SIGN_PASSWORD) { throw "FOTOSORT_SIGN_PASSWORD fehlt." }

$signtool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
if (-not $signtool) {
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
        Where-Object { $_.Directory.Parent.Name -match '^\d+(\.\d+)+$' } |
        Sort-Object { [version]$_.Directory.Parent.Name } -Descending |
        Select-Object -First 1 -ExpandProperty FullName
}
if (-not $signtool) { throw "signtool.exe nicht gefunden (Windows SDK installieren)." }

# Zeitstempel: Die Signatur bleibt damit auch nach Ablauf des Zertifikats gültig.
# Zeitstempeldienste fallen gelegentlich kurz aus – deshalb mehrere Dienste und Wiederholungen.
$dienste = @("http://timestamp.digicert.com", "http://timestamp.sectigo.com")
for ($versuch = 1; $versuch -le 3; $versuch++) {
    foreach ($ts in $dienste) {
        & $signtool sign /fd sha256 /f $pfx /p $env:FOTOSORT_SIGN_PASSWORD /tr $ts /td sha256 /d "FotoSortierer" $Datei
        if ($LASTEXITCODE -eq 0) { Write-Host "Signiert: $Datei"; exit 0 }
        Write-Warning "Signieren mit Zeitstempel $ts fehlgeschlagen (Versuch $versuch)."
    }
    Start-Sleep -Seconds (5 * $versuch)
}
throw "Signieren fehlgeschlagen: $Datei"
