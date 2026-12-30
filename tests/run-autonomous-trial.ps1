param(
    [switch]$Resume,
    [switch]$SkipOpticsSweep,
    [switch]$KeepEnvironment,
    [ValidateRange(44,120)][ValidateScript({ $_ % 2 -eq 0 })][int]$ExamSeconds = 44,
    [ValidateRange(1024,65535)][int]$ApiPort = 56411,
    [ValidateRange(1024,65535)][int]$AiPort = 56412,
    [string]$PythonExecutable = "",
    [string]$AiImage = "examguardian-dev-ai_service",
    [string]$WeightsVolume = "examguardian-dev_deepface_cache"
)
$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot -Parent
if (!$PythonExecutable) {
    $venvPy = Join-Path $root 'Inference\venv\Scripts\python.exe'
    $PythonExecutable = if (Test-Path $venvPy) { $venvPy } else { 'python' }
}

$protectedPorts = @(80, 443, 4200, 4321, 5000, 5432, 8000, 8080, 8081)
. (Join-Path $PSScriptRoot 'disposable-ports.ps1')
$ApiPort = Resolve-DisposablePort $ApiPort ($protectedPorts + $AiPort) -Explicit:($PSBoundParameters.ContainsKey('ApiPort'))
$AiPort = Resolve-DisposablePort $AiPort ($protectedPorts + $ApiPort) -Explicit:($PSBoundParameters.ContainsKey('AiPort'))
if (($protectedPorts -contains $ApiPort) -or ($protectedPorts -contains $AiPort) -or ($ApiPort -eq $AiPort)) {
    throw 'ApiPort and AiPort must be distinct disposable loopback ports outside standard dev/prod ports.'
}

function Check-Exit([string]$operation) {
    if ($LASTEXITCODE -ne 0) { throw "$operation failed (exit $LASTEXITCODE)." }
}

[string[]]$resumeArgs = if ($Resume) { @('--resume') } else { @() }

if (!$SkipOpticsSweep) {
    Write-Output "=== [Stage 1/2] 3D Pinhole Camera-Geometry & Phone-Scale Neural Sweep ==="
    & $PythonExecutable -m tests.ai_realism.scripts.run_autonomous_trial --stage optics-sweep @resumeArgs
    Check-Exit 'Stage 1 optics-sweep'
}

Write-Output "=== [Stage 2/2] Autonomous 6-Student Production Docker Cohort Trial ==="
$jwtKey = 'examguardian-integration-test-signing-key-2026'
$aiKey = 'examguardian-integration-test-ai-key-autonomous-2026'
$jwtIssuer = 'ExamGuardianTest'
$jwtAudience = 'ExamGuardianTestClient'
$bootstrapPassword = 'Contract-Bootstrap-Password-2026!'

$suffix = [Guid]::NewGuid().ToString('N').Substring(0, 10)
$network = "examguardian-autotrial-$suffix"
$db = "examguardian-autotrial-db-$suffix"
$api = "examguardian-autotrial-api-$suffix"
$ai = "examguardian-autotrial-ai-$suffix"
$images = "examguardian-autotrial-images-$suffix"
$recordings = "examguardian-autotrial-rec-$suffix"

try {
    docker build --build-arg "EnableDevelopmentTools=false" -t examguardian-core-contract:local (Join-Path $root 'Core') | Out-Null
    Check-Exit 'Core Docker build'
    docker volume inspect $WeightsVolume | Out-Null
    Check-Exit "DeepFace weights volume ($WeightsVolume)"

    docker network create $network | Out-Null
    Check-Exit 'Trial Docker network'

    docker run -d --name $db --network $network --network-alias db --tmpfs /var/lib/postgresql/data `
        -e POSTGRES_USER=tester -e POSTGRES_PASSWORD=examguardian-test-only -e POSTGRES_DB=examguardian_test `
        postgres:16-alpine | Out-Null
    Check-Exit 'PostgreSQL container'

    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        docker exec $db pg_isready -h 127.0.0.1 -U tester -d examguardian_test *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw 'PostgreSQL not ready.' }

    $apiSettings = @(
        '-e', 'ConnectionStrings__DefaultConnection=Host=db;Database=examguardian_test;Username=tester;Password=examguardian-test-only',
        '-e', "Jwt__Key=$jwtKey",
        '-e', "Jwt__Issuer=$jwtIssuer",
        '-e', "Jwt__Audience=$jwtAudience",
        '-e', "AiService__ApiKey=$aiKey",
        '-e', 'Bootstrap__ExaminerLogin=admin',
        '-e', "Bootstrap__ExaminerPassword=$bootstrapPassword",
        '-e', 'Development__AllowIdentityBypass=false',
        '-e', 'ASPNETCORE_ENVIRONMENT=Production',
        '-e', 'Privacy__RequireExplicitConsent=true',
        '-e', 'Security__AuthRequestsPerMinute=10000',
        '-e', 'Logging__LogLevel__Default=Warning',
        '-v', "${images}:/app/InferenceImages",
        '-e', 'INFERENCE_IMAGES_PATH=/app/InferenceImages',
        '-v', "${recordings}:/app/ExamVideos",
        '-e', 'RECORDING_REVIEW=1'
    )

    docker run --rm --network $network @apiSettings examguardian-core-contract:local --migrate | Out-Null
    Check-Exit 'Production database migration'

    docker run -d --name $api --network $network --network-alias api -p "127.0.0.1:${ApiPort}:8080" @apiSettings examguardian-core-contract:local | Out-Null
    Check-Exit 'Core API container'

    $ready = $false
    for ($i = 0; $i -lt 45; $i++) {
        try {
            $resp = Invoke-WebRequest "http://127.0.0.1:${ApiPort}/health/ready" -UseBasicParsing -TimeoutSec 1
            if ($resp.StatusCode -eq 200) { $ready = $true; break }
        } catch {}
        Start-Sleep -Seconds 1
    }
    if (!$ready) { docker logs $api; throw 'Core API not ready.' }

    $source = Join-Path $root 'Inference'
    $mounts = @('-v', "${recordings}:/app/recordings:ro", '-e', 'RECORDING_REVIEW_PATH=/app/recordings')
    $parts = @('api','core','main.py','model-manifest.json','download_motion_models.py')
    foreach ($model in 'motion','silero') {
        if (Test-Path -LiteralPath "$source/models/$model" -PathType Container) { $parts += "models/$model" }
    }
    foreach ($part in $parts + @(Get-ChildItem "$source/models/*.py" | ForEach-Object { "models/$($_.Name)" })) {
        $mounts += @('--mount', "type=bind,source=$source/$part,target=/app/$part,readonly")
    }

    docker run -d --name $ai --network $network -p "127.0.0.1:${AiPort}:8000" @mounts `
        -v "${images}:/app/images" -v "${WeightsVolume}:/home/app/.deepface:ro" `
        -e INFERENCE_IMAGES_PATH=/app/images -e "AI_API_KEY=$aiKey" `
        -e IDENTITY_CHECK_WARMUP_INTERVAL_SECONDS=15 `
        -e "JWT__ISSUER=$jwtIssuer" -e "JWT__AUDIENCE=$jwtAudience" $AiImage | Out-Null
    Check-Exit 'Inference AI container'

    $ready = $false
    for ($i = 0; $i -lt 120; $i++) {
        if ((docker inspect -f '{{.State.Running}}' $ai) -ne 'true') { break }
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:${AiPort}/health/ready" -TimeoutSec 2
            if ($health.ready) { $ready = $true; break }
        } catch {}
        Start-Sleep -Seconds 1
    }
    if (!$ready) { docker logs --tail 40 $ai; throw 'Inference AI not ready.' }

    $env:EXAMGUARDIAN_TEST_URL = "http://127.0.0.1:${ApiPort}"
    $env:EXAMGUARDIAN_TEST_AI_URL = "http://127.0.0.1:${AiPort}"
    $env:EXAMGUARDIAN_TEST_KEY = $jwtKey
    $env:EXAMGUARDIAN_TEST_AI_KEY = $aiKey
    $env:EXAMGUARDIAN_TEST_ISSUER = $jwtIssuer
    $env:EXAMGUARDIAN_TEST_AUDIENCE = $jwtAudience
    $env:EXAMGUARDIAN_TEST_PASSWORD = $bootstrapPassword
    $env:EXAMGUARDIAN_TEST_DB_CONTAINER = $db
    $env:EXAMGUARDIAN_TEST_API_CONTAINER = $api
    $env:EXAMGUARDIAN_TEST_AI_CONTAINER = $ai

    [string[]]$cohortArgs = if ($Resume -or !$SkipOpticsSweep) { @('--resume') } else { @() }
    & $PythonExecutable -m tests.ai_realism.scripts.run_autonomous_trial --stage docker-cohort @cohortArgs --exam-seconds $ExamSeconds
    Check-Exit 'Stage 2 docker-cohort'

    Write-Output "Report saved to tests/ai_realism/results/autonomous_trial/autonomous_trial_report.md"
} finally {
    $ErrorActionPreference = 'Continue'
    if (!$KeepEnvironment) {
        docker rm --force $ai $api $db 2>$null | Out-Null
        docker volume rm $images $recordings 2>$null | Out-Null
        docker network rm $network 2>$null | Out-Null
    } else {
        Write-Output "Retained trial containers: $network $db $api $ai"
    }
}
