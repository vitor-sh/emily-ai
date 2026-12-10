param([Parameter(Mandatory = $true)][string]$Versao)

# Gera o Emily.exe e o instalador a partir desta fonte. Uso, veja WINDOWS.md:
#   powershell -ExecutionPolicy Bypass -File windows-build\build-local.ps1 -Versao 1.1.72
# A senha mestra fica só nesta janela. O .env é copiado para a raiz do build
# e apagado no fim, mesmo se o build falhar.
$ErrorActionPreference = 'Stop'
$fonte  = Split-Path $PSScriptRoot -Parent
$python = if ($env:EMILY_BUILD_PYTHON) { $env:EMILY_BUILD_PYTHON } else { "$fonte\.venv-build\Scripts\python.exe" }
$versao = $Versao
$env:Path = "$env:LOCALAPPDATA\Microsoft\WinGet\Links;${env:ProgramFiles(x86)}\Inno Setup 6;$env:Path"
$env:PYTHONUTF8 = '1'
$senha = Read-Host 'Senha mestra da Emily' -AsSecureString
$env:EMILY_MASTER_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringUni(
    [Runtime.InteropServices.Marshal]::SecureStringToGlobalAllocUnicode($senha))
Copy-Item "$env:LOCALAPPDATA\Emily\.env" "$fonte\.env" -Force
Push-Location $fonte
try {
    # O PyInstaller escreve o progresso no stderr. Pelo cmd, o 2>&1 junta tudo
    # antes de chegar ao PowerShell, que então não confunde log com erro.
    New-Item -ItemType Directory -Force "$fonte\dist" | Out-Null
    & cmd /c "`"$python`" build_emily_windows.py --version $versao --gateway-url https://emily-hiucksam.duckdns.org/bridge 2>&1" |
        Tee-Object "$fonte\dist\build.log"
    if ($LASTEXITCODE) { throw "build falhou (código $LASTEXITCODE); veja dist\build.log" }
    Write-Host "`nPronto: $fonte\dist\installer\Emily-Setup-$versao.exe" -ForegroundColor Green
} finally {
    Remove-Item "$fonte\.env", "$fonte\windows-build\acesso-privado.json" -Force -ErrorAction SilentlyContinue
    Remove-Item Env:EMILY_MASTER_PASSWORD -ErrorAction SilentlyContinue
    git -C $fonte checkout -q -- windows-build/windows-release.json Emily.spec 2>$null
    Pop-Location
}
