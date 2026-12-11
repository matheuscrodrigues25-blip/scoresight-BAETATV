# Run from the extracted portable folder, or pass -Exe.
param(
    [string]$Exe = ".\scoresight.exe",
    [string]$TailscaleOrigin = "",
    [switch]$SingleSource,
    [switch]$NoHybrid,
    [switch]$NoLedOne
)
$ErrorActionPreference = "Stop"
$Exe = (Resolve-Path -LiteralPath $Exe).Path
if ($TailscaleOrigin) {
    $uri = [Uri]$TailscaleOrigin
    if ($uri.Scheme -ne "https" -or
        -not $uri.Host.EndsWith(".ts.net") -or
        $uri.AbsolutePath -ne "/" -or
        $uri.Query -or $uri.Fragment -or $uri.UserInfo) {
        throw "Informe somente uma origem HTTPS privada .ts.net, sem caminho ou chave."
    }
}
$names = @("SCORESIGHT_DUAL_PHONE", "SCORESIGHT_PPOCR_HYBRID",
           "SCORESIGHT_PPOCR_LED_ONE", "SCORESIGHT_PHONE_TAILSCALE_URL")
$old = @{}
foreach ($name in $names) {
    $old[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
try {
    $env:SCORESIGHT_DUAL_PHONE = if ($SingleSource) { "0" } else { "1" }
    $env:SCORESIGHT_PPOCR_HYBRID = if ($NoHybrid) { "0" } else { "1" }
    $env:SCORESIGHT_PPOCR_LED_ONE = if ($NoLedOne) { "0" } else { "1" }
    $env:SCORESIGHT_PHONE_TAILSCALE_URL = $TailscaleOrigin
    Write-Host "Perfil independente: baetatv-final-teste. Use somente uma copia do overlay."
    Write-Host "Feche a outra instancia do ScoreSight antes de usar a camera auxiliar."
    Write-Host "Acesse a aba UNO: Link da camera auxiliar. Inicie em Dry run."
    Start-Process -FilePath $Exe -WorkingDirectory (Split-Path -Parent $Exe) -ArgumentList @("--profile", "baetatv-final-teste", "--port", "18099") -Wait
} finally {
    foreach ($name in $names) {
        [Environment]::SetEnvironmentVariable($name, $old[$name], "Process")
    }
}
