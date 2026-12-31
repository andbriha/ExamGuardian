param([switch]$OpeningIdentity, [switch]$RestartCore, [switch]$NativeOnly, [switch]$DevelopmentTools, [switch]$KeepEnvironment, [switch]$ProductionEnvironment, [string]$InferencePython, [string]$PythonExecutable="python",
      [switch]$TwoStudents, [ValidateRange(2,50)][int]$Students, [ValidateRange(15,150)][int]$ChunkSeconds=15, [string]$AiImage="examguardian-dev-ai_service", [string]$WeightsVolume="examguardian-dev_deepface_cache",
      [ValidateRange(1,500)][int]$Questions=1, [ValidateRange(0,600)][int]$CooldownSeconds=0,
      [ValidateRange(1,10)][int]$Cohorts=1, [switch]$RestartInference,
      [ValidateRange(1,64)][int]$AiMallocArenas, [ValidateRange(1,256)][int]$QueueLimit,
      [ValidateRange(1,3)][int]$FrameInterval=1, [switch]$AdaptiveFrames, [ValidateRange(1,15)][int]$ReplayMinutes, [ValidateSet('Light','Standard','Verified')][string]$ReplayProfile, [switch]$QtAudio, [switch]$FaceTransitions, [switch]$Gpu, [switch]$DeskCamera, [switch]$PaperActivity,
      [ValidateRange(1024,65535)][int]$ApiPort=55111, [ValidateRange(1024,65535)][int]$AiPort=55112,
      [ValidateRange(1024,65535)][int]$NativeHttpsPort=55113)
$ErrorActionPreference='Stop'
if ($NativeOnly -and (!$env:EXAMGUARDIAN_NATIVE_CLIENT -or $Students -or $TwoStudents -or $PaperActivity -or $RestartInference)) {
    throw 'Use -NativeOnly with EXAMGUARDIAN_NATIVE_CLIENT and without cohort options.'
}
if ($RestartCore -and (!$ProductionEnvironment -or $DevelopmentTools -or $NativeOnly -or $Students -or $TwoStudents -or $RestartInference -or $PaperActivity)) {
    throw 'Run -RestartCore separately with -ProductionEnvironment.'
}
$protectedPorts=@(4200,4321,5000,5432,8000,8080,8081)
. (Join-Path $PSScriptRoot 'disposable-ports.ps1')
$ApiPort = Resolve-DisposablePort $ApiPort ($protectedPorts + @($AiPort, $NativeHttpsPort)) -Explicit:($PSBoundParameters.ContainsKey('ApiPort'))
$AiPort = Resolve-DisposablePort $AiPort ($protectedPorts + @($ApiPort, $NativeHttpsPort)) -Explicit:($PSBoundParameters.ContainsKey('AiPort'))
if ($env:EXAMGUARDIAN_NATIVE_CLIENT) {
    $NativeHttpsPort = Resolve-DisposablePort $NativeHttpsPort ($protectedPorts + @($ApiPort, $AiPort)) -Explicit:($PSBoundParameters.ContainsKey('NativeHttpsPort'))
}
if (($protectedPorts -contains $ApiPort) -or ($protectedPorts -contains $AiPort) -or ($ApiPort -eq $AiPort)) {
    throw 'ApiPort and AiPort must be distinct disposable loopback ports outside standard dev/prod ports.'
}
if ($env:EXAMGUARDIAN_NATIVE_CLIENT -and ($NativeHttpsPort -in ($protectedPorts + @($ApiPort, $AiPort)))) {
    throw 'NativeHttpsPort must be a distinct disposable loopback port.'
}
$jwtKey='examguardian-integration-test-signing-key-2026'
$aiKey='examguardian-integration-test-ai-key'
$jwtIssuer='ExamGuardianTest'
$jwtAudience='ExamGuardianTestClient'
$bootstrapPassword='Contract-Bootstrap-Password-2026!'
if ($PaperActivity) {
    if ($Students -and $Students -ne 2) { throw 'Use -PaperActivity with two students.' }
    $Students = 2
    $DeskCamera = $true
    $Questions = [Math]::Max(3, $Questions)
}
if ($ReplayProfile -and !$ReplayMinutes) { throw 'A profile replay requires -ReplayMinutes.' }
if ($ReplayMinutes) {
    if (!$Students -or $RestartInference -or $RestartCore -or $FaceTransitions -or $PaperActivity -or
        $Cohorts -gt 1 -or $CooldownSeconds -or ($PSBoundParameters.ContainsKey("ChunkSeconds") -and $ChunkSeconds -ne 60)) {
        throw 'Use -ReplayMinutes with -Students as a separate classroom replay with 60-second clips.'
    }
    $DeskCamera = $true
    $QtAudio = $true
    $AdaptiveFrames = $true
    $ChunkSeconds = 60
    if (!$PSBoundParameters.ContainsKey("Questions")) { $Questions = 30 }
}
if ($QtAudio -and (!($Students -or $TwoStudents) -or $RestartInference -or $ChunkSeconds % 5 -ne 0)) {
    throw 'Use -QtAudio with a classroom test and a multiple of five seconds per chunk.'
}
if ($AdaptiveFrames -and ($FrameInterval -ne 1 -or $FaceTransitions -or $RestartInference -or !($Students -or $TwoStudents))) {
    throw 'Use -AdaptiveFrames with a classroom test and no fixed interval or scripted face transitions.'
}
if ($DeskCamera -and ($RestartInference -or !($Students -or $TwoStudents))) {
    throw 'Use -DeskCamera with -Students or -TwoStudents.'
}
if ($Gpu -and !($Students -or $TwoStudents -or $RestartInference)) {
    throw 'Use -Gpu with -Students, -TwoStudents or -RestartInference.'
}
if ($FaceTransitions -and ($RestartInference -or $FrameInterval -ne 1 -or !($Students -or $TwoStudents))) {
    throw 'Use -FaceTransitions with -Students or -TwoStudents at one frame per second.'
}
if ($OpeningIdentity) {
    if ($RestartCore -or $RestartInference -or $NativeOnly -or $Students -or $ReplayMinutes) {
        throw 'Run -OpeningIdentity separately from recovery and load tests.'
    }
    $TwoStudents = $true
}
if ($RestartInference) {
    if ($Students -or $TwoStudents -or $Cohorts -gt 1 -or $Questions -gt 1 -or $CooldownSeconds -or $FrameInterval -gt 1) {
        throw 'Run -RestartInference separately from the load test.'
    }
    $TwoStudents = $true
}
if ($Students) { $TwoStudents = $true } else { $Students = 2 }
if (($Questions -gt 1 -or $CooldownSeconds -or $Cohorts -gt 1 -or $AiMallocArenas -or $QueueLimit -or $FrameInterval -gt 1) -and !$TwoStudents) { throw 'Use load options with -Students or -TwoStudents.' }
$root=Split-Path $PSScriptRoot -Parent
$suffix=[Guid]::NewGuid().ToString('N').Substring(0,10)
$network="examguardian-contract-$suffix"
$db="examguardian-contract-db-$suffix"
$api="examguardian-contract-api-$suffix"
$ai="examguardian-contract-ai-$suffix"
$images="examguardian-contract-images-$suffix"
$recordings="examguardian-contract-recordings-$suffix"
$stateVolume="examguardian-contract-state-$suffix"
$pgData = "examguardian-contract-pgdata-$suffix"
$dbStorage = if ($RestartCore) { @('-v', "${pgData}:/var/lib/postgresql/data") } else { @('--tmpfs', '/var/lib/postgresql/data') }
$media=Join-Path ([IO.Path]::GetTempPath()) "examguardian-contract-$suffix"
New-Item -ItemType Directory -Path $media | Out-Null
function Check-Exit([string]$operation) { if ($LASTEXITCODE -ne 0) { throw "$operation failed." } }
try {
    $devFlag=if($DevelopmentTools){'true'}else{'false'}
    docker build --build-arg "EnableDevelopmentTools=$devFlag" -t examguardian-core-contract:local (Join-Path $root 'Core'); Check-Exit 'API build'
    docker network create $network | Out-Null; Check-Exit 'Test network'
    docker run -d --name $db --network $network --network-alias db @dbStorage -e POSTGRES_USER=tester -e POSTGRES_PASSWORD=examguardian-test-only -e POSTGRES_DB=examguardian_test postgres:16-alpine | Out-Null; Check-Exit 'Test database'
    $ready=$false
    for ($i=0;$i -lt 30;$i++) { docker exec $db pg_isready -h 127.0.0.1 -U tester -d examguardian_test *> $null; if ($LASTEXITCODE -eq 0) {$ready=$true;break}; Start-Sleep -Seconds 1 }
    if (!$ready) {throw 'Test database not ready.'}
    $runtimeEnvironment=if($ProductionEnvironment){'Production'}else{'Development'}
    $apiSettings=@('-e', 'ConnectionStrings__DefaultConnection=Host=db;Database=examguardian_test;Username=tester;Password=examguardian-test-only', '-e', "Jwt__Key=$jwtKey", '-e', "Jwt__Issuer=$jwtIssuer", '-e', "Jwt__Audience=$jwtAudience", '-e', "AiService__ApiKey=$aiKey", '-e', 'Bootstrap__ExaminerLogin=admin', '-e', "Bootstrap__ExaminerPassword=$bootstrapPassword", '-e', "Development__AllowIdentityBypass=$devFlag", '-e', "ASPNETCORE_ENVIRONMENT=$runtimeEnvironment", '-e', 'Security__AuthRequestsPerMinute=10000', '-e', 'Logging__LogLevel__Default=Warning')
    if ($ProductionEnvironment) {
        # Exercise the production consent default without a configuration override.
        $prevPref = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $before = docker run --rm --network $network @apiSettings examguardian-core-contract:local 2>&1
        $beforeExit = $LASTEXITCODE
        $ErrorActionPreference = $prevPref
        if ($beforeExit -eq 0 -or ($before -join "`n") -notmatch 'Database migration required') {throw 'Production must reject an unmigrated database.'}
        docker run --rm --network $network @apiSettings examguardian-core-contract:local --migrate
        Check-Exit 'Explicit production migration'
    }
    if ($TwoStudents) {
        docker volume inspect $WeightsVolume | Out-Null
        Check-Exit 'Existing DeepFace model cache'
        if ($env:INFERENCE_STAGGER_CAMERA_START -eq 'true') {
            $apiSettings += @('-e', 'AiService__StaggerCameraStart=true')
        }
        $apiSettings += @('-e', 'AiService__InternalUrl=http://ai_service:8000', '-v', "${images}:/app/InferenceImages", '-e', 'INFERENCE_IMAGES_PATH=/app/InferenceImages')
        $apiSettings += @('-v', "${recordings}:/app/ExamVideos", '-e', 'RECORDING_REVIEW=1')
    }
    if ($env:EXAMGUARDIAN_NATIVE_CLIENT) {
        # Production refresh cookies require TLS. Keep test trust local to the Qt process.
        & $PythonExecutable (Join-Path $PSScriptRoot 'native_test_tls.py') $media
        Check-Exit 'Create temporary native client TLS certificate'
        $env:EXAMGUARDIAN_TEST_TLS_PORT = "$NativeHttpsPort"
        $env:EXAMGUARDIAN_TEST_CA = Join-Path $media 'ca.pem'
        $apiSettings += @('-p', "127.0.0.1:${NativeHttpsPort}:8443",
            '--mount', "type=bind,source=$media,target=/test-tls,readonly",
            '-e', 'ASPNETCORE_URLS=http://+:8080;https://+:8443',
            '-e', 'Kestrel__Certificates__Default__Path=/test-tls/server.pem',
            '-e', 'Kestrel__Certificates__Default__KeyPath=/test-tls/server.key')
    }
    docker run -d --name $api --network $network --network-alias api -p "127.0.0.1:${ApiPort}:8080" @apiSettings examguardian-core-contract:local | Out-Null; Check-Exit 'Test API'
    $ready=$false
    for ($i=0;$i -lt 45;$i++) { try { $response=Invoke-WebRequest "http://127.0.0.1:${ApiPort}/health/ready" -UseBasicParsing -TimeoutSec 1; if ($response.StatusCode -eq 200) {$ready=$true;break} } catch {}; Start-Sleep -Seconds 1 }
    if (!$ready) {docker logs $api; throw 'Test API not ready.'}
    # The fixture belongs to the runner; keep API/AI runtime users unchanged.
    $fixtureUser=@()
    if ($IsLinux -or $IsMacOS) { $fixtureUser=@('--user', "$(id -u):$(id -g)") }
    docker run --rm @fixtureUser --entrypoint ffmpeg --mount "type=bind,source=$media,target=/test" examguardian-core-contract:local -loglevel error -f lavfi -i color=c=gray:s=160x120:d=1 -an -c:v libx264 -pix_fmt yuv420p -y /test/contract.mp4; Check-Exit 'Test video generation'
    $env:EXAMGUARDIAN_TEST_REQUIRE_CONSENT = if ($ProductionEnvironment) { '1' } else { '0' }
    $env:EXAMGUARDIAN_TEST_DEVELOPMENT=$devFlag
    $env:EXAMGUARDIAN_TEST_URL="http://127.0.0.1:${ApiPort}"
    $env:EXAMGUARDIAN_TEST_KEY=$jwtKey
    $env:EXAMGUARDIAN_TEST_AI_KEY=$aiKey
    $env:EXAMGUARDIAN_TEST_ISSUER=$jwtIssuer
    $env:EXAMGUARDIAN_TEST_AUDIENCE=$jwtAudience
    $env:EXAMGUARDIAN_TEST_PASSWORD=$bootstrapPassword
    $env:EXAMGUARDIAN_TEST_DB_CONTAINER=$db
    $env:EXAMGUARDIAN_TEST_API_CONTAINER=$api
    $env:EXAMGUARDIAN_TEST_VIDEO=Join-Path $media 'contract.mp4'
    if ($RestartCore) {
        & $PythonExecutable (Join-Path $PSScriptRoot 'test_core_restart.py')
        Check-Exit 'Core and PostgreSQL recovery without AI'
        return
    }
    if ($TwoStudents) {
        $source = Join-Path $root 'Inference'
        $mounts = @('-v', "${recordings}:/app/recordings:ro", '-e', 'RECORDING_REVIEW_PATH=/app/recordings')
        $parts = @('api','core','main.py','model-manifest.json','download_motion_models.py')
        foreach ($model in 'motion','silero') {
            if (Test-Path -LiteralPath "$source/models/$model" -PathType Container) { $parts += "models/$model" }
        }
        foreach ($part in $parts + @(Get-ChildItem "$source/models/*.py" | ForEach-Object { "models/$($_.Name)" })) {
            $mounts += @('--mount', "type=bind,source=$source/$part,target=/app/$part,readonly")
        }
        $aiSettings = @()
        if ($Gpu) {
            $aiSettings += @('--gpus', '1', '-e', 'YOLO_DEVICE=cuda:0', '-e', 'TF_FORCE_GPU_ALLOW_GROWTH=true')
        }
        if ($AiMallocArenas) { $aiSettings += @('-e', "MALLOC_ARENA_MAX=$AiMallocArenas") }
        if ($QueueLimit) { $aiSettings += @('-e', "INFERENCE_QUEUE_LIMIT=$QueueLimit") }
        docker run -d --name $ai --pids-limit 256 --network $network --network-alias ai_service -p "127.0.0.1:${AiPort}:8000" @mounts @aiSettings -e OMP_WAIT_POLICY=PASSIVE -e OPENBLAS_NUM_THREADS=1 -e INFERENCE_CPU_THREADS -e INFERENCE_FRAME_WORKERS -e INFERENCE_FRAME_BUDGET_FPS -e INFERENCE_STAGGER_CAMERA_START `
            -v "${stateVolume}:/app/state" -v "${images}:/app/images" -v "${WeightsVolume}:/home/app/.deepface:ro" `
            -e INFERENCE_IMAGES_PATH=/app/images -e "AI_API_KEY=$aiKey" `
            -e "JWT__ISSUER=$jwtIssuer" -e "JWT__AUDIENCE=$jwtAudience" $AiImage | Out-Null
        Check-Exit 'Test Inference'
        $ready=$false
        for ($i=0;$i -lt 120;$i++) {
            if ((docker inspect -f '{{.State.Running}}' $ai) -ne 'true') { break }
            try {
                $health = Invoke-RestMethod "http://127.0.0.1:${AiPort}/health/ready" -TimeoutSec 2
                if ($health.ready) { $ready=$true; break }
            } catch {}
            Start-Sleep -Seconds 1
        }
        if (!$ready) { docker logs --tail 35 $ai; throw 'Test Inference not ready.' }
        $env:EXAMGUARDIAN_TEST_AI_URL="http://127.0.0.1:${AiPort}"
        $env:EXAMGUARDIAN_TEST_DESK_CAMERA=[int]$DeskCamera.IsPresent
        $env:EXAMGUARDIAN_TEST_PAPER_ACTIVITY=[int]$PaperActivity.IsPresent
        $env:EXAMGUARDIAN_TEST_STUDENTS="$Students"
        $env:EXAMGUARDIAN_TEST_QUESTIONS="$Questions"
        $env:EXAMGUARDIAN_TEST_COOLDOWN="$CooldownSeconds"
        $env:EXAMGUARDIAN_TEST_COHORTS="$Cohorts"
        $env:EXAMGUARDIAN_TEST_QT_AUDIO=[int]$QtAudio.IsPresent
        $env:EXAMGUARDIAN_TEST_ADAPTIVE_FRAMES=[int]$AdaptiveFrames.IsPresent
        $env:EXAMGUARDIAN_TEST_FRAME_INTERVAL="$FrameInterval"
        $env:EXAMGUARDIAN_TEST_FACE_TRANSITIONS=[int]$FaceTransitions.IsPresent
        $env:EXAMGUARDIAN_TEST_CHUNK_SECONDS="$ChunkSeconds"
        $env:EXAMGUARDIAN_TEST_AI_CONTAINER=$ai
        if ($OpeningIdentity) {
            & $PythonExecutable (Join-Path $PSScriptRoot 'test_opening_identity.py')
            Check-Exit 'Real-model waiting-room identity check'
            return
        }
        if ($RestartInference) {
            & $PythonExecutable (Join-Path $PSScriptRoot 'test_inference_restart.py')
            Check-Exit 'Inference restart'
            return
        }
        if ($ReplayMinutes) {
            & $PythonExecutable (Join-Path $PSScriptRoot 'classroom_replay.py') $ReplayMinutes $ReplayProfile
            Check-Exit 'Classroom replay'
            return
        }
        & $PythonExecutable (Join-Path $PSScriptRoot 'test_two_students.py')
        Check-Exit 'Concurrent students'
        return
    }
    if ($env:EXAMGUARDIAN_NATIVE_CLIENT) {
        if ($env:EXAMGUARDIAN_REHEARSAL_CLIENT) {
            & $PythonExecutable (Join-Path $PSScriptRoot 'rehearsal_multi_qt.py')
            Check-Exit 'Multi-process Qt recording and individual disconnect'
        }
        & $PythonExecutable (Join-Path $PSScriptRoot 'test_native_contract.py')
        Check-Exit 'Native Qt login, consent and recovery contracts'
        if ($NativeOnly) { return }
    }
    docker run --rm @fixtureUser --entrypoint ffmpeg --mount "type=bind,source=$media,target=/test" examguardian-core-contract:local -loglevel error -f lavfi -i color=c=gray:s=160x120:d=1 -f lavfi -i anullsrc=r=16000:cl=mono -t 1 -c:a aac -c:v libx264 -pix_fmt yuv420p -y /test/with-audio.mp4
    Check-Exit 'Silent audio track fixture'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_proctoring_contract.py'); Check-Exit 'Modular proctoring contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_entry_window.py'); Check-Exit 'Entry window contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_manual_checkin_contract.py'); Check-Exit 'Manual check-in contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_pilot_operations_contract.py'); Check-Exit 'Pilot operations contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_core_contract.py'); Check-Exit 'Core contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_group_workflow.py'); Check-Exit 'Group workflow contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_security_workflow.py'); Check-Exit 'Security workflow contracts'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_retention_contract.py'); Check-Exit 'Retention contract'
    & $PythonExecutable (Join-Path $PSScriptRoot 'test_gdpr_contract.py'); Check-Exit 'GDPR privacy contracts'
    if ($InferencePython) { & $InferencePython (Join-Path $PSScriptRoot 'inference_core_auth_contract.py'); Check-Exit 'Real Inference/Core authentication' }
} finally {
    $ErrorActionPreference = 'Continue'
    if (!$KeepEnvironment) {
        if ($TwoStudents) { docker rm --force $ai 2>$null | Out-Null }
        docker rm --force $api $db 2>$null | Out-Null
        if ($RestartCore) { docker volume rm $pgData 2>$null | Out-Null }
        if ($TwoStudents) { docker volume rm $images $recordings $stateVolume 2>$null | Out-Null }
        docker network rm $network 2>$null | Out-Null
        if ($env:EXAMGUARDIAN_NATIVE_CLIENT) {
            foreach ($file in 'ca.pem', 'server.pem', 'server.key') {
                Remove-Item -LiteralPath (Join-Path $media $file) -ErrorAction SilentlyContinue
            }
        }
    } else { Write-Output "Retained test resources: $network $db $api $ai $images" }
}
