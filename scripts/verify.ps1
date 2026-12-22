param([string]$BuildVersion='', [string]$OfflineDownloads='')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
Set-Location -LiteralPath $root
$sandbox=Join-Path $env:TEMP ('rag-'+[Guid]::NewGuid().ToString('N').Substring(0,12))
$env:STUDIO_NO_BROWSER='1'
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:STUDIO_RELEASE_DIR=Join-Path $root 'release'

function Set-ProfileFolder($name) {
    $env:STUDIO_TEST_ROOT=Join-Path $sandbox $name
    $env:STUDIO_HOME=Join-Path $env:STUDIO_TEST_ROOT 'rag-sales-assistant'
}
function Invoke-Launcher($folder,$cmd) {
    & (Join-Path $folder $cmd)
    if($LASTEXITCODE){throw "Launcher failed ($cmd)"}
}
function Test-Product($folder, $expected) {
    $client=New-Object Net.WebClient
    $client.Encoding=[Text.Encoding]::UTF8
    $client.Proxy=$null
    $state=Join-Path $env:STUDIO_HOME 'service.json'
    try{
        Invoke-Launcher $folder '启动产品.cmd'
        $info=Get-Content -LiteralPath $state -Raw|ConvertFrom-Json
        Invoke-Launcher $folder '启动产品.cmd'
        if((Get-Content -LiteralPath $state -Raw|ConvertFrom-Json).pid -ne $info.pid){throw 'Duplicate instance'}
        $url="http://127.0.0.1:$($info.port)/rag/"
        if($client.DownloadString($url) -notmatch 'play-example'){throw 'Missing demo'}
        $null=$client.DownloadString($url+'settings')
        $null=$client.DownloadData($url+'sample.pdf')
        $cfg=$client.DownloadString($url+'api/settings')|ConvertFrom-Json
        if(!$cfg.token -or !$cfg.doc.text -or $cfg.doc.text.key){throw 'Profile isolation failed'}
        for($i=0;$i -lt 240;$i++){
            $local=$client.DownloadString($url+'api/local-model')|ConvertFrom-Json
            if(!$local.busy){break}
            Start-Sleep -Milliseconds 500
        }
        $envReport=$client.DownloadString($url+'api/environment')|ConvertFrom-Json
        if(!$envReport.webReady -or !$envReport.sampleAvailable -or $envReport.pid -ne $info.pid -or $envReport.build -ne $info.build){throw 'Launcher identity failed'}
        if($envReport.models.textConfigured -or $envReport.components.database -ne 'ready'){throw 'Unexpected profile'}
        if($envReport.localEnvironmentReady -ne ($expected -eq 'ready')){throw 'Incorrect environment status'}
        if($expected -eq 'ready' -and $envReport.components.semanticSearch -ne 'ready'){throw 'Missing vector verification'}
        if($local.state -ne $expected){throw "Expected $expected but received $($local.state)"}
        if($expected -eq 'ready' -and (!$local.ready -or $local.message -notmatch '512')){throw 'BGE not ready'}
        if($expected -eq 'network'){
            & $tester "$root/scripts/check_recovery.py" $info.port $env:STUDIO_RELEASE_DIR
            if($LASTEXITCODE){throw 'Offline recovery failed'}
        }
        Write-Host "Web + BGE $expected OK"
    }finally{
        $client.Dispose()
        Invoke-Launcher $folder '停止产品.cmd'
    }
}

Set-ProfileFolder '源码 空格'
$env:STUDIO_OFFLINE='0'
if($OfflineDownloads){
    $cache=New-Item -ItemType Directory -Force -Path "$env:STUDIO_HOME\downloads"
    Get-ChildItem -LiteralPath $OfflineDownloads -File|Copy-Item -Destination $cache.FullName
    $env:STUDIO_OFFLINE='1'
}
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root\studio.ps1" prepare
if($LASTEXITCODE){throw 'Bootstrap failed'}
$engine=(Get-ChildItem "$env:STUDIO_HOME\engines" -Directory|Select-Object -First 1).FullName
$env:RAG_BGE_DIR="$engine\models"
$env:VECTOR_LIBS=Join-Path $engine ((Get-Content "$engine\vectors.json" -Raw|ConvertFrom-Json).folder)
$env:STUDIO_OFFLINE='1'
foreach($name in 'msvcp140.dll','msvcp140_1.dll'){
    $auth=Get-AuthenticodeSignature -LiteralPath "$env:VECTOR_LIBS\vc\$name"
    if($auth.Status -ne 'Valid' -or $auth.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation'){throw 'Runtime signature mismatch'}
}
& "$engine\runtime\python.exe" -B -c "import sys,unittest,os;sys.path[:0]=['.','tests',os.environ['VECTOR_LIBS']];sys.exit(not unittest.TextTestRunner().run(unittest.defaultTestLoader.discover('tests')).wasSuccessful())"
if($LASTEXITCODE){throw 'Regression failed'}
Test-Product $root 'ready'
Invoke-Launcher $root '检查运行环境.cmd'
if($BuildVersion){
    python scripts/build_portable.py $BuildVersion
    if($LASTEXITCODE){throw 'Build failed'}
    $zip=Join-Path $env:STUDIO_RELEASE_DIR "rag-sales-assistant-v$BuildVersion-windows-x64.zip"
    python scripts/audit.py $zip
    if($LASTEXITCODE){throw 'Archive audit failed'}
    $fresh=Join-Path $sandbox '中文 解压'
    python -m zipfile -e $zip $fresh
    if($LASTEXITCODE){throw 'Extract failed'}
    Set-ProfileFolder '全新 便携版'
    $env:RAG_BGE_DIR=$null
    $env:VECTOR_LIBS=$null
    $tester=(Get-Command python.exe).Source
    $savePath=$env:Path
    $env:Path="$env:SystemRoot\system32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    try{
        Test-Product $fresh 'ready'
        if(Get-ChildItem "$env:STUDIO_HOME\downloads" -File){throw 'Offline installation accessed downloads'}
        Set-ProfileFolder '缺少模型'
        $cache=New-Item -ItemType Directory -Force -Path "$env:STUDIO_HOME\downloads"
        Get-ChildItem -LiteralPath "$sandbox\源码 空格\rag-sales-assistant\downloads" -File |
            Where-Object Extension -in '.whl','.zip' | Where-Object Name -ne 'rag-bge-small-zh-v1.5-onnx-512.zip' |
            Copy-Item -Destination $cache.FullName
        Test-Product $root 'network'
    }finally{$env:Path=$savePath}
}
