# Controle les trois projets quand ils sont cote a cote : contrats, puis tous les tests.
$racine = Split-Path $PSScriptRoot
$echecs = @()

function Invoke-Etape($nom, $dossier, $commande) {
    Write-Host "`n== $nom" -ForegroundColor Green
    if (-not (Test-Path $dossier)) { $script:echecs += "$nom (dossier absent)"; return }
    Push-Location $dossier
    $global:LASTEXITCODE = 0
    try { & $commande } catch { Write-Host $_; $global:LASTEXITCODE = 1 }
    if ($LASTEXITCODE -ne 0) { $script:echecs += $nom }
    Pop-Location
}

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
Invoke-Etape 'Contrats' $PSScriptRoot { & $python manage.py contrats --verifier }
Invoke-Etape 'Backend' $PSScriptRoot { & $python manage.py test }
Invoke-Etape 'Web' "$racine\web" { npm test }
Invoke-Etape 'Web, construction' "$racine\web" { npm run build }
Invoke-Etape 'Mobile, analyse' "$racine\mobile" { flutter analyze }
Invoke-Etape 'Mobile' "$racine\mobile" { flutter test }

if ($echecs) { Write-Host "`nA corriger : $($echecs -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "`nLes trois projets sont synchronises." -ForegroundColor Green
