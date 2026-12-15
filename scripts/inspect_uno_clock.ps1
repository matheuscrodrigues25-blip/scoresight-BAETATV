# Read-only inspection of the actual UNO/Singular overlay model.
# Does not send any scoreboard commands or change its design.
$ErrorActionPreference = 'Stop'
$secret = Read-Host 'Cole o token de acesso UNO (ou URL Singular); nao sera exibido' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
try {
    $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}
if ($value -match '^https://app\.singular\.live/apiv2/controlapps/([A-Za-z0-9_-]+)(?:/(?:model|control|command))?/?$') {
    $token = $Matches[1]
} elseif ($value -match '^[A-Za-z0-9_-]+$') {
    $token = $value
} else {
    Write-Host 'Formato invalido. Use apenas o token de acesso, nao a URL de output.'
    exit 1
}
try {
    $model = Invoke-RestMethod -Method Get -TimeoutSec 15 -Uri ("https://app.singular.live/apiv2/controlapps/" + $token + "/model")
} catch {
    # Do not print the exception: its URL may contain the token.
    Write-Host 'Nao foi possivel consultar o modelo. Confira o token e a conexao.'
    exit 2
} finally {
    Remove-Variable token,value,secret -ErrorAction SilentlyContinue
}
function Find-ClockFields($nodes) {
    foreach ($node in @($nodes)) {
        foreach ($field in @($node.model)) {
            if ($null -eq $field) { continue }
            if (("$($field.id) $($field.title)") -match '(?i)clock|time|shot|ocr|cronometro|timer') {
                [PSCustomObject]@{
                    composition = [string]$node.name
                    subCompositionId = [string]$node.id
                    fieldId = [string]$field.id
                    title = [string]$field.title
                    type = [string]$field.type
                }
            }
        }
        if ($node.subcompositions) { Find-ClockFields $node.subcompositions }
    }
}
$fields = @(Find-ClockFields $model)
if ($fields.Count -eq 0) {
    Write-Host 'Nenhum campo de relogio encontrado no modelo retornado.'
} else {
    $fields | ConvertTo-Json -Depth 4
}
Write-Host 'Inspecao concluida: somente GET, nenhuma mudanca enviada ao overlay.'
