param([string]$BuildVersion='')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
Set-Location -LiteralPath $root
$meta=Get-Content -LiteralPath "$root\runtime-lock.json" -Raw -Encoding UTF8|ConvertFrom-Json
$env:STUDIO_TEST_ROOT=Join-Path $env:TEMP ('ds-'+[Guid]::NewGuid().ToString('N').Substring(0,12))
$env:STUDIO_NO_BROWSER='1'
$env:STUDIO_HOME=Join-Path $env:STUDIO_TEST_ROOT $meta.id
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root\studio.ps1" prepare
if($LASTEXITCODE){throw 'Bootstrap failed'}
$engine=(Get-ChildItem "$env:STUDIO_HOME\engines" -Directory|Select-Object -First 1).FullName
if($meta.page -eq 'video'){
  $env:Path="$engine\runtime\node-v24.14.0-win-x64;$engine\runtime\ffmpeg-8.1.2-essentials_build\bin;$env:Path"
  node --test test/*.test.mjs
}else{
  $env:RAG_BGE_DIR="$engine\models"
  & "$engine\runtime\python.exe" -B -c "import sys,unittest,os;sys.path[:0]=['.','tests'];sys.exit(not unittest.TextTestRunner().run(unittest.defaultTestLoader.discover('tests' if os.path.isdir('tests') else '.')).wasSuccessful())"
}
if($LASTEXITCODE){throw 'Regression failed'}
function Test-StudioStart($folder){
  try{
    & "$folder\启动产品.cmd"
    if($LASTEXITCODE){throw 'Launch failed'}
    $info=Get-Content -LiteralPath "$env:STUDIO_HOME\service.json" -Raw|ConvertFrom-Json
    $url="http://127.0.0.1:$($info.port)/$($meta.page)/"
    $cfg=Invoke-RestMethod ($url+'api/settings')
    if(!$cfg.token -or !$cfg.doc.text -or $cfg.doc.text.key){throw 'Profile isolation failed'}
    if($meta.page -eq 'rag' -and $cfg.local -notmatch '512'){throw 'BGE inference failed'}
    if($meta.page -eq 'video'){ $null=Invoke-RestMethod ($url+'api/reports/sample') }
    $null=Invoke-WebRequest -UseBasicParsing $url
    $null=Invoke-WebRequest -UseBasicParsing ($url+'settings')
  }finally{& "$folder\停止产品.cmd"}
}
Test-StudioStart $root
if($BuildVersion){
    python scripts/build_portable.py $BuildVersion
    if($LASTEXITCODE){throw 'Build failed'}
    $zip=(Get-Item "release\$($meta.id)-v$BuildVersion-windows-x64.zip").FullName
    python scripts/audit.py $zip
    if($LASTEXITCODE){throw 'Archive audit failed'}
    $fresh=Join-Path $env:STUDIO_TEST_ROOT '中文 smoke'
    python -m zipfile -e $zip $fresh
    if($LASTEXITCODE){throw 'Extract failed'}
    $env:STUDIO_TEST_ROOT=Join-Path $env:STUDIO_TEST_ROOT 'portable profile'
    $env:STUDIO_HOME=Join-Path $env:STUDIO_TEST_ROOT $meta.id
    Test-StudioStart $fresh
}
