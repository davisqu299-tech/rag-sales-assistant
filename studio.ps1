param([ValidateSet('start','stop','check','prepare')][string]$Action='start')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$root=$PSScriptRoot
$meta=Get-Content -LiteralPath (Join-Path $root 'runtime-lock.json') -Raw -Encoding UTF8|ConvertFrom-Json
$id=$meta.id
$dir=Join-Path $env:LOCALAPPDATA "DavisStudio\$id"
if($env:STUDIO_TEST_ROOT){$dir=Join-Path $env:STUDIO_TEST_ROOT $id}
$env:STUDIO_HOME=$dir
$cache=Join-Path $dir 'downloads'
$portable=Test-Path -LiteralPath "$root\manifest.json"
$code=if($portable){"$root\app"}else{$root}
function Get-StudioHash($path){
  $stream=[IO.File]::OpenRead($path)
  $hasher=[Security.Cryptography.SHA256]::Create()
  try{return [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','')}finally{$stream.Dispose();$hasher.Dispose()}
}
$signature=(Get-StudioHash "$root\runtime-lock.json").Substring(0,12)
$base=if($portable){$root}else{"$dir\engines\$signature"}
$run=Join-Path $base 'runtime'
$state=Join-Path $dir 'service.json'
function New-StudioFolder($folder){[IO.Directory]::CreateDirectory($folder)|Out-Null}
function Test-FileDigest($path,$digest){return ((Test-Path -LiteralPath $path -PathType Leaf) -and (Get-StudioHash $path) -eq $digest)}
function Get-StudioFile($item){
    $dest=Join-Path $cache $item.file
    if(Test-FileDigest $dest $item.sha){return $dest}
    Write-Host "下载并校验 $($item.file)"
    $temp="$dest.partial"
    # Keep slow transfers alive. Resume only the matching pinned file, never install partial data.
    if(Test-FileDigest $temp $item.sha){
        [IO.File]::Copy($temp,$dest,$true)
        [IO.File]::Delete($temp)
        return $dest
    }
    Write-Host '首次下载可能较久，请保持窗口开启。网络中断后可以再次双击启动。'
    $curl="$env:SystemRoot\System32\curl.exe"
    $common=@('-q','-fL','--proto','=https','--proto-redir','=https','--connect-timeout','25','--speed-limit','512','--speed-time','90','--progress-bar')
    for($attempt=1;$attempt -le 3;$attempt++){
        $offset=@()
        if((Test-Path -LiteralPath $temp -PathType Leaf) -and (Get-Item -LiteralPath $temp).Length -gt 0){
            Write-Host '正在尝试从已下载的位置继续…'
            $offset=@('-C','-')
        }
        & $curl @common @offset -o $temp $item.url
        $exitCode=$LASTEXITCODE
        if($exitCode -eq 0){
            if(Test-FileDigest $temp $item.sha){break}
            [IO.File]::Delete($temp)
            if($offset.Count -gt 0 -and $attempt -lt 3){continue}
            throw "校验失败，未使用 $($item.file)。请重新下载。"
        }
        # Some HTTPS file servers decline range requests. Fall back to a full transfer.
        if($offset.Count -gt 0 -and $exitCode -in 22,33,36){
            [IO.File]::Delete($temp)
        }
        if($attempt -eq 3){throw "下载失败，请检查网络后重试。也可将相同版本的 $($item.file) 放入产品 downloads 目录。"}
        Start-Sleep -Seconds 2
    }
    [IO.File]::Copy($temp,$dest,$true)
    [IO.File]::Delete($temp)
    return $dest
}
function Expand-StudioFile($file,$folder){
    New-StudioFolder $folder
    $prefix=[IO.Path]::GetFullPath($folder).TrimEnd('\')+'\'
    $archive=[IO.Compression.ZipFile]::OpenRead($file)
    try{
        foreach($part in $archive.Entries){
            if(!$part.Name){continue}
            $output=[IO.Path]::GetFullPath((Join-Path $folder $part.FullName))
            if(!$output.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)){throw '归档文件目录无效。'}
            # Windows PowerShell can hit MAX_PATH inside npm's nested package tree.
            if($output.Length -ge 240 -and $output -match '^[A-Za-z]:\\'){$output='\\?\'+$output}
            New-StudioFolder ([IO.Path]::GetDirectoryName($output))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($part,$output,$true)
        }
    }finally{$archive.Dispose()}
}
function Initialize-Environment{
    if(!$portable -and !(Test-Path -LiteralPath "$base\ready")){
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        foreach($item in $meta.files){
            $src=Get-StudioFile $item
            switch($item.kind){
                'python' {Expand-StudioFile $src $run}
                'wheel' {Expand-StudioFile $src "$run\Lib\site-packages"}
                'node' {Expand-StudioFile $src $run}
                'ffmpeg' {Expand-StudioFile $src $run}
                'model' {New-StudioFolder "$base\models";[IO.File]::Copy($src,"$base\models\$($item.file)",$true)}
            }
        }
        if($meta.page -ne 'video'){
            [IO.File]::WriteAllLines("$run\python312._pth",@('python312.zip','.','Lib/site-packages','import site'),[Text.Encoding]::ASCII)
        }
        [IO.File]::WriteAllText("$base\ready",$signature)
    }
    Set-Location -LiteralPath $code
    if($meta.page -eq 'video'){
        $node="$run\node-v24.14.0-win-x64"
        $ff="$run\ffmpeg-8.1.2-essentials_build\bin"
        $env:Path="$node;$ff;$env:Path"
        $env:FFMPEG_PATH="$ff\ffmpeg.exe"
        $env:FFPROBE_PATH="$ff\ffprobe.exe"
        $script:exe="$node\node.exe"
        $env:VIDEO_DATA_DIR="$dir\data"
        if(!$portable){
            $lockHash=(Get-StudioHash "$code\package-lock.json")
            if(!(Test-Path -LiteralPath "$code\node_modules\.studio-$lockHash")){
                Write-Host '正在按锁文件准备前端和服务依赖…'
                & $script:exe "$node\node_modules\npm\bin\npm-cli.js" ci --ignore-scripts --no-audit --no-fund --include=dev
                if($LASTEXITCODE){throw '依赖下载失败，请检查网络后重新启动。'}
                [IO.File]::WriteAllText("$code\node_modules\.studio-$lockHash",$lockHash)
            }
            & $script:exe scripts/build.mjs
            if($LASTEXITCODE){throw '前端构建失败。'}
        }
        foreach($fftool in @($env:FFMPEG_PATH,$env:FFPROBE_PATH)){
            & $fftool -version | Out-Null
            if($LASTEXITCODE){throw '视频处理工具不可用。'}
        }
    }else{
        $script:exe="$run\python.exe"
        if($meta.page -eq 'rag'){
            $env:RAG_BGE_DIR="$base\models"
            foreach($item in $meta.files){
                if($item.kind -eq 'model' -and !(Test-FileDigest "$base\models\$($item.file)" $item.sha)){
                    Write-Host '本机模型文件损坏，请在模型设置页修复。'
                }
            }
            & $script:exe -c "import pypdf,numpy,tokenizers,onnxruntime"
            if($LASTEXITCODE){throw '向量依赖无法加载，请检查运行环境及 Windows x64 运行库。'}
        }else{
            & $script:exe prepare_assets.py
            if($LASTEXITCODE){throw '示例素材准备失败，请使用完整的解压目录。'}
        }
    }
}
function Get-CurrentService{
    if(!(Test-Path -LiteralPath $state)){return}
    $rec=Get-Content -Raw -LiteralPath $state -Encoding UTF8 | ConvertFrom-Json
    $proc=Get-Process -Id $rec.pid -ErrorAction SilentlyContinue
    if($proc -and $proc.StartTime.ToUniversalTime().Ticks.ToString() -eq $rec.ticks){return $rec}
}
function Show-Studio($url){
    Write-Host "产品已就绪 $url"
    if(!$env:STUDIO_NO_BROWSER){
        try{Start-Process -FilePath $url}catch{Write-Host '请复制上方地址到浏览器。'}
    }
}
function Invoke-Studio{
    if(![Environment]::Is64BitOperatingSystem){throw '需要 Windows x64。'}
    foreach($folder in @($dir,$cache,"$dir\data","$dir\logs","$dir\backups")){New-StudioFolder $folder}
    $old=Get-CurrentService
    if($Action -eq 'stop'){
        if($old){
            [IO.File]::WriteAllText("$dir\stop-$($old.pid)",'stop')
            $proc=Get-Process -Id $old.pid -ErrorAction SilentlyContinue
            if($proc -and !$proc.WaitForExit(15000)){throw '服务仍在处理任务，请稍后再检查。'}
        }
        Write-Host '服务已停止。'
        return
    }
    if($old -and $Action -eq 'start'){Show-Studio "http://127.0.0.1:$($old.port)/$($meta.page)/";return}
    Write-Host "正在准备 $($meta.title) …"
    if(([IO.DriveInfo]::new([IO.Path]::GetPathRoot($dir))).AvailableFreeSpace -lt 250MB){throw '磁盘剩余空间不足，请清理后重试。'}
    Initialize-Environment
    if($Action -eq 'prepare'){Write-Host '环境已准备';return}
    if($Action -eq 'check'){
        if($meta.page -eq 'rag'){& $exe -c "import sys;sys.path.insert(0,'.');import server;print(server.diagnostic())"}
        Write-Host '运行环境检查完成。数据目录位于 %LOCALAPPDATA%\DavisStudio 下对应的产品文件夹。'
        if($old){Write-Host "运行中，端口 $($old.port)"}else{Write-Host '当前未运行。'}
        return
    }
    $port=$meta.port
    try{
        $sock=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$port)
        $sock.ExclusiveAddressUse=$true
        $sock.Start()
    }catch{
        $sock=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
        $sock.Start()
        $port=$sock.LocalEndpoint.Port
        Write-Host "默认端口已被占用，改用 $port。"
    }finally{$sock.Stop()}
    $url="http://127.0.0.1:$port/$($meta.page)/"
    $env:VIDEO_PORT="$port"
    if($meta.page -eq 'video'){$arguments='server/main.mjs'}
    else{
        $module=if($meta.page -eq 'rag'){'server'}else{'app'}
        $arguments="-B -c ""import sys;sys.path.insert(0,'.');import $module;$module.main()"" --port $port"
        & $exe -B -c "import sys;sys.path.insert(0,'.');import studio;studio.backup()"
        if($LASTEXITCODE){throw '数据库备份或完整性检查失败，未启动。'}
    }
    $proc=Start-Process -FilePath $exe -ArgumentList $arguments -WindowStyle Hidden -WorkingDirectory $code -RedirectStandardOutput "$dir\logs\service.txt" -RedirectStandardError "$dir\logs\errors.txt" -PassThru
    $record=@{port=$port;pid=$proc.Id;ticks=$proc.StartTime.ToUniversalTime().Ticks.ToString()}
    $wc=New-Object Net.WebClient
    $wc.Proxy=$null
    for($i=0;$i -lt 180;$i++){
        Start-Sleep -Milliseconds 350
        if($proc.HasExited){throw '服务启动失败，请检查运行环境、数据目录和本地端口。'}
        try{$health=$wc.DownloadString($url+'health')|ConvertFrom-Json}catch{continue}
        if($health.status -in 'ok','ready'){
            [IO.File]::WriteAllText($state,($record|ConvertTo-Json))
            Show-Studio $url
            return
        }
    }
    [IO.File]::WriteAllText("$dir\stop-$($proc.Id)",'stop')
    throw '启动超时，请检查运行环境。'
}
$mutex=[Threading.Mutex]::new($false,"Local\DavisStudio-$id")
$locked=$false
try{
    try{$locked=$mutex.WaitOne(120000)}catch [Threading.AbandonedMutexException]{$locked=$true}
    if(!$locked){throw '已有启动操作，请稍后再试。'}
    Invoke-Studio
}catch{
    $message=if($_.Exception -is [Management.Automation.RuntimeException] -and $_.Exception.Message -notmatch '[A-Za-z]:\\'){$_.Exception.Message}else{'准备失败，请确认已完整解压、有足够磁盘空间及读写权限。'}
    Write-Host $message
    exit 1
}finally{
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
