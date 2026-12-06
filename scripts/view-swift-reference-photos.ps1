param([string]$Photo)

$ErrorActionPreference = 'Stop'
$configPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'clouds.yaml'
$config = @{}
$fields = 'auth_url|username|password|project_name|user_domain_name|project_domain_name|object_store_endpoint_override'
foreach ($line in (Select-String -LiteralPath $configPath -Pattern "^\s+($fields):\s*(.*)$")) {
    $groups = $line.Matches[0].Groups
    $field = $groups[1].Value
    if ($config.ContainsKey($field)) { throw "Duplicate configuration field: $field" }
    $value = $groups[2].Value.Trim()
    if ($value.StartsWith('"') -and $value.EndsWith('"')) {
        try { $value = ConvertFrom-Json -InputObject $value }
        catch { throw "Invalid configuration field: $field" }
    } elseif ($value.StartsWith("'") -and $value.EndsWith("'")) {
        $value = $value.Substring(1, $value.Length - 2).Replace("''", "'")
    }
    $config[$field] = $value
}
foreach ($field in ($fields -split '\|')) {
    if (!$config[$field]) { throw "Missing configuration field: $field" }
}

$auth = @{
    auth = @{
        identity = @{
            methods = @('password')
            password = @{
                user = @{
                    name = $config.username
                    domain = @{ name = $config.user_domain_name }
                    password = $config.password
                }
            }
        }
        scope = @{
            project = @{
                name = $config.project_name
                domain = @{ name = $config.project_domain_name }
            }
        }
    }
} | ConvertTo-Json -Depth 10 -Compress

$identity = $config.auth_url.TrimEnd('/')
if (!$identity.EndsWith('/v3')) { $identity += '/v3' }
$login = Invoke-WebRequest -UseBasicParsing -Uri "$identity/auth/tokens" -Method Post -ContentType 'application/json' -Body $auth -TimeoutSec 15
$token = [string]@($login.Headers['X-Subject-Token'])[0]
if (!$token) { throw 'Keystone did not return an authentication token.' }
$headers = @{ 'X-Auth-Token' = $token }
$container = $config.object_store_endpoint_override.TrimEnd('/') + '/reference-photos'

if (!$Photo) {
    $response = Invoke-WebRequest -UseBasicParsing -Uri "${container}?format=json" -Headers $headers -TimeoutSec 15
    $objects = ConvertFrom-Json -InputObject $response.Content
    foreach ($object in $objects) { $object.name }
    return
}

if ($Photo -notmatch '^[a-zA-Z0-9_-]+\.(jpe?g|png)$') { throw 'Enter a JPEG or PNG object name from the list.' }
$destination = Join-Path $env:TEMP ("swift-" + [guid]::NewGuid().ToString('N') + "-" + $Photo)
$objectUrl = "$container/$([Uri]::EscapeDataString($Photo))"
Invoke-WebRequest -UseBasicParsing -Uri $objectUrl -Headers $headers -OutFile $destination -TimeoutSec 20
$destination
