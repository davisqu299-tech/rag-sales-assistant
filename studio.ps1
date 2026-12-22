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
$base=if($portable){$root}else{"$dir\engines\core-$signature"}
$run=Join-Path $base 'runtime'
$state=Join-Path $dir 'service.json'
function New-StudioFolder($folder){[IO.Directory]::CreateDirectory($folder)|Out-Null}
function Test-FileDigest($path,$digest){return ((Test-Path -LiteralPath $path -PathType Leaf) -and (Get-StudioHash $path) -eq $digest)}

$headless=$env:STUDIO_NO_BROWSER -eq '1'
$keyboard=!$headless -and ![Console]::IsInputRedirected
$script:live=$false
$script:opened=$false
$script:transfer=$false
$script:phase='本机检查'
$script:width=if([Console]::IsOutputRedirected){80}else{[Console]::WindowWidth}

function Clear-StudioLine {
    if($script:live){
        Write-Host ''
        $script:live=$false
    }
}
function Write-StudioLine($message,$color='Gray'){
    Clear-StudioLine
    Write-Host $message -ForegroundColor $color
}
function Write-StudioStep($n,$label){
    $script:phase=$label
    Write-StudioLine ""
    Write-StudioLine "[$n/5] $label" Cyan
}
function Show-StudioProgress([long]$received,[long]$total){
    if($total -gt 0){
        $pct=[Math]::Min(100,[Math]::Floor(100.0*$received/$total))
        $fill=[int][Math]::Floor($pct/5)
        $bar=('#'*$fill)+('-'*(20-$fill))
        $line='  [{0}] {1,3}%  {2:N2} / {3:N2} MiB' -f $bar,$pct,($received/1MB),($total/1MB)
    }else{
        $line='  已接收 {0:N2} MiB  {1}' -f ($received/1MB),('.'*(1+(Get-Date).Second%3))
    }
    if([Console]::IsOutputRedirected -or $script:width -lt 60){
        $bucket=if($total){"$total-"+[int][Math]::Floor($pct/10)}else{"unknown-"+[int]($received/1MB)}
        if($bucket -ne $script:bucket){Write-Host $line;$script:bucket=$bucket}
    }else{
        Write-Host ("`r"+$line.PadRight(58)) -NoNewline -ForegroundColor Cyan
        $script:live=$true
    }
}
function Read-StudioKey([int]$ms,$keys){
    $watch=[Diagnostics.Stopwatch]::StartNew()
    do{
        if($keyboard -and [Console]::KeyAvailable){
            $key=[Console]::ReadKey($true).Key.ToString()
            if($keys -contains $key){return $key}
        }
        Start-Sleep -Milliseconds 70
    }while($ms -lt 0 -or $watch.ElapsedMilliseconds -lt $ms)
}
function Receive-StudioFile($url,$temp){
    [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
    $offset=if(Test-Path -LiteralPath $temp){(Get-Item -LiteralPath $temp).Length}else{0}
    for($i=0;$i -lt 6;$i++){
        if(([Uri]$url).Scheme -ne 'https'){throw '下载地址不安全，已停止。'}
        $request=[Net.HttpWebRequest]::Create($url)
        $request.AllowAutoRedirect=$false
        $request.Timeout=25000
        $request.ReadWriteTimeout=30000
        if($offset){$request.AddRange([long]$offset)}
        try{$response=$request.GetResponse()}catch [Net.WebException]{
            $reply=$_.Exception.Response
            if($reply){
                if([int]$reply.StatusCode -eq 416){[IO.File]::Delete($temp)}
                $reply.Close()
            }
            throw
        }
        try{
            if([int]$response.StatusCode -in 301,302,303,307,308){
                $url=[Uri]::new([Uri]$url,$response.Headers['Location']).AbsoluteUri
                continue
            }
            $total=$response.ContentLength
            if([int]$response.StatusCode -eq 200){$offset=0}
            elseif([int]$response.StatusCode -eq 206 -and $response.Headers['Content-Range'] -match "^bytes $offset-\d+/(\d+|\*)$"){
                $total=if($Matches[1] -eq '*'){0}else{[long]$Matches[1]}
            }else{throw '下载范围不符。'}
            $mode=if($offset){'Append'}else{'Create'}
            $out=[IO.File]::Open($temp,$mode,'Write','None')
            try{
                $stream=$response.GetResponseStream()
                $buffer=New-Object byte[] 65536
                $clock=[Diagnostics.Stopwatch]::StartNew()
                $stall=[Diagnostics.Stopwatch]::StartNew()
                $last=$offset
                Show-StudioProgress $offset $total
                while(($n=$stream.Read($buffer,0,$buffer.Length)) -gt 0){
                    $out.Write($buffer,0,$n)
                    $offset+=$n
                    if($offset -gt 100MB){throw '文件大小异常。'}
                    if($offset-$last -ge 1024){$stall.Restart();$last=$offset}
                    if($stall.Elapsed.TotalSeconds -gt 90){throw '连接超时。'}
                    if($clock.ElapsedMilliseconds -ge 200){Show-StudioProgress $offset $total;$clock.Restart()}
                }
                Show-StudioProgress $offset $total
                if($total -gt 0 -and $offset -ne $total){throw '下载不完整。'}
                return
            }finally{$out.Dispose();Clear-StudioLine}
        }finally{$response.Dispose()}
    }
    throw '下载跳转次数过多。'
}
function Get-StudioFile($item){
    $dest=Join-Path $cache $item.file
    if(Test-FileDigest $dest $item.sha){
        Write-StudioLine "  [已有] $($item.file) 缓存校验通过" Green
        return $dest
    }
    $temp="$dest.partial"
    if(!(Test-FileDigest $temp $item.sha)){
        if($env:STUDIO_OFFLINE -eq '1'){throw "缺少 $($item.file)，请联网后重新启动。"}
        $script:transfer=$true
        for($attempt=1;$attempt -le 3;$attempt++){
            Write-StudioLine "  [下载] $($item.file)  $(([Uri]$item.url).Host)  第 $attempt 次尝试" Cyan
            try{Receive-StudioFile $item.url $temp}catch{
                if($attempt -eq 3){throw "$($item.file) 下载失败，请检查网络、剩余空间和目录权限。"}
                Start-Sleep -Seconds 1
                continue
            }
            Write-StudioLine '  [校验] 正在验证文件完整性' Cyan
            if(Test-FileDigest $temp $item.sha){break}
            [IO.File]::Delete($temp)
            if($attempt -eq 3){throw "$($item.file) 校验失败，未安装。"}
        }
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
            # Windows PowerShell may hit MAX_PATH in long directories.
            if($output.Length -ge 240 -and $output -match '^[A-Za-z]:\\'){$output='\\?\'+$output}
            New-StudioFolder ([IO.Path]::GetDirectoryName($output))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($part,$output,$true)
        }
    }finally{$archive.Dispose()}
}

function Test-StudioRuntime($module){
    if(!(Test-Path -LiteralPath $exe -PathType Leaf)){return $false}
    $ErrorActionPreference='Continue'
    $null=& $exe -B -c "import $module,sys,struct;assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8" 2>$null
    return ($LASTEXITCODE -eq 0)
}
function Initialize-Environment {
    Set-Location -LiteralPath $code
    $env:RAG_BGE_DIR="$base\models"
    $basic=Test-StudioRuntime 'sqlite3,ssl'
    $pdf=$basic -and (Test-StudioRuntime 'pypdf')
    if(!$basic -or !$pdf){
        if(!$basic){Write-StudioLine '  [缺失] Python 3.12、SQLite 或 SSL 需要准备' Yellow}
        if(!$pdf){Write-StudioLine '  [待检查] PDF 解析组件' Yellow}
        if($portable){throw '内置基础组件不完整，请重新完整解压 Windows 版。'}
        if($Action -eq 'check'){throw '基础组件未就绪。离线检查不会下载文件，双击「启动产品」可修复。'}
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        if(!$basic){
            $python=$meta.files|Where-Object kind -eq 'python'
            Expand-StudioFile (Get-StudioFile $python) $run
            [IO.File]::WriteAllLines("$run\python312._pth",@('python312.zip','.','Lib/site-packages','import site'),[Text.Encoding]::ASCII)
            if(!(Test-StudioRuntime 'sqlite3,ssl')){throw 'Python 运行组件无法加载，请检查解压目录及 Windows 运行库。'}
            $pdf=Test-StudioRuntime 'pypdf'
        }
        if(!$pdf){
            $wheel=$meta.files|Where-Object file -like 'pypdf-*.whl'
            Expand-StudioFile (Get-StudioFile $wheel) "$run\Lib\site-packages"
            if(!(Test-StudioRuntime 'pypdf')){throw 'PDF 解析组件修复失败，请检查目录权限。'}
        }
    }
    if(!$portable -and $Action -ne 'check'){[IO.File]::WriteAllText("$base\basic-v2",$signature)}
    $tag=if($basic){'已有'}else{'安装完成'}
    Write-StudioLine "  [$tag] Python 3.12 x64  校验通过" Green
    Write-StudioLine "  [$tag] SQLite · SSL  检查通过" Green
    $tag=if($pdf){'已有'}else{'安装完成'}
    Write-StudioLine "  [$tag] PDF 解析组件  检查通过" Green
}
function Get-StudioBuild {
    # A checkout can change without a tag or even a .git directory (Download ZIP).
    $files=@("$root\studio.ps1","$root\runtime-lock.json")
    if($portable){$files+="$root\manifest.json"}
    foreach($folder in @($code,"$code\web","$code\config_ui","$code\sample")){
        $files+=@(Get-ChildItem -LiteralPath $folder -File | Where-Object Extension -in '.py','.css','.js','.html','.svg','.pdf' | Sort-Object Name | ForEach-Object FullName)
    }
    $hashes=foreach($f in $files){Get-StudioHash $f}
    $sha=[Security.Cryptography.SHA256]::Create()
    try{return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::ASCII.GetBytes(($hashes -join '')))).Replace('-','').Substring(0,20)}finally{$sha.Dispose()}
}
function Get-CurrentService {
    if(!(Test-Path -LiteralPath $state)){return}
    try{$rec=Get-Content -Raw -LiteralPath $state -Encoding UTF8|ConvertFrom-Json}catch{throw '启动记录无法读取，请检查运行环境。'}
    if(!$rec.pid -or [int]$rec.port -lt 1 -or [int]$rec.port -gt 65535){throw '启动记录不完整，请检查运行环境。'}
    $proc=Get-Process -Id $rec.pid -ErrorAction SilentlyContinue
    if(!$proc -or $proc.StartTime.ToUniversalTime().Ticks.ToString() -ne $rec.ticks){return}
    if($proc.ProcessName -ne 'python'){throw '现有进程身份无法确认，已停止本次操作。'}
    return $rec
}
function Invoke-StudioApi($route,$token='',$repair=$false){
    $req=[Net.HttpWebRequest]::Create($script:url+$route)
    $req.Proxy=$null
    $req.Timeout=4000
    $req.ReadWriteTimeout=4000
    $req.AllowAutoRedirect=$false
    if($token){
        $req.Method='POST'
        $req.ContentLength=0
        $req.Headers['Origin']=$req.RequestUri.GetLeftPart([UriPartial]::Authority)
        $req.Headers['X-Studio']=$token
        if($repair){$req.Headers['X-Repair']='1'}
    }
    try{
        $res=$req.GetResponse()
        try{
            $reader=[IO.StreamReader]::new($res.GetResponseStream(),[Text.Encoding]::UTF8)
            try{return ($reader.ReadToEnd()|ConvertFrom-Json)}finally{$reader.Dispose()}
        }finally{$res.Dispose()}
    }catch{throw '本机服务未响应或数据库无法读取，请先检查运行环境，再用「停止产品」正常退出。'}
}
function Confirm-StudioService($record){
    $health=Invoke-StudioApi 'health'
    if($health.status -ne 'ok' -or $health.mode -ne 'local-rag' -or $health.pid -ne $record.pid){
        throw '无法确认服务身份。请使用对应版本的「停止产品」关闭旧服务。'
    }
    $report=Invoke-StudioApi 'api/environment'
    if(!$report.webReady -or $report.pid -ne $record.pid -or $report.build -ne $record.build){
        throw '服务版本与启动记录不一致，请先停止旧版再启动。'
    }
    return $report
}
function Open-StudioPage([bool]$sample=$false){
    if($script:opened){return}
    $null=Confirm-StudioService $script:record
    $target=$script:url
    if($sample){$target+='#example'}
    $script:opened=$true
    if($sample){Write-StudioLine "  示例地址  $target" Green}
    if(!$headless){
        try{Start-Process -FilePath $target}catch{Write-StudioLine '  浏览器未能打开，请复制上方地址。' Yellow}
    }
}
function Stop-StudioService($old){
    if(!$old){Write-StudioLine '当前没有运行中的产品。';return}
    $script:url="http://127.0.0.1:$($old.port)/rag/"
    $health=Invoke-StudioApi 'health'
    if($health.pid -ne $old.pid -or $health.mode -ne 'local-rag'){throw '服务身份未确认。请使用原版本的「停止产品」。'}
    try{
        $report=Invoke-StudioApi 'api/environment'
        if($report.busy){Write-StudioLine '正在取消后台准备，保留已下载的文件以便续传。' Yellow}
    }catch{Write-StudioLine '环境检查不可用，正在关闭已验证的产品服务。' Yellow}
    $proc=Get-Process -Id $old.pid -ErrorAction SilentlyContinue
    if($proc -and $proc.StartTime.ToUniversalTime().Ticks.ToString() -eq $old.ticks){
        [IO.File]::WriteAllText("$dir\stop-$($old.pid)",'stop')
        if(!$proc.WaitForExit(32000)){throw '服务仍在处理任务，请稍后再检查。'}
    }
    Write-StudioLine '服务已停止。历史记录、配置和已下载的组件均已保留。' Green
}
function Start-StudioService {
    $port=$meta.port
    try{
        $sock=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$port)
        $sock.ExclusiveAddressUse=$true
        $sock.Start()
    }catch{
        $sock=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
        $sock.Start()
        $port=$sock.LocalEndpoint.Port
        Write-StudioLine "  默认端口已被占用，改用 $port。" Yellow
    }finally{$sock.Stop()}
    $script:url="http://127.0.0.1:$port/rag/"
    $backup=Start-Process -FilePath $exe -ArgumentList '-B -c "import sys;sys.path.insert(0,''.'');import studio;studio.backup()"' -WorkingDirectory $code -WindowStyle Hidden -PassThru -Wait
    if($backup.ExitCode){throw '数据库备份或完整性检查失败。已保留原始数据，请检查磁盘空间及备份。'}
    Write-StudioLine '  [完成] 工作区检查通过，正在启动本机服务' Cyan
    # The web server must not inherit the launcher's console or redirected pipes.
    $child=& $exe -B -c "import sys;sys.path.insert(0,'.');import environment;environment.spawn($port)" 2>$null
    if($LASTEXITCODE -or !$child){throw '无法创建后台服务，请检查运行环境。'}
    $proc=Get-Process -Id ([int]$child) -ErrorAction SilentlyContinue
    if(!$proc){throw '后台服务未能启动，请检查运行环境。'}
    $script:record=@{port=$port;pid=$proc.Id;ticks=$proc.StartTime.ToUniversalTime().Ticks.ToString();build=$env:STUDIO_BUILD_ID}
    try{
        for($i=0;$i -lt 100;$i++){
            Start-Sleep -Milliseconds 300
            if($proc.HasExited){throw '服务启动失败，请检查数据库、配置文件及端口。'}
            try{$health=Invoke-StudioApi 'health'}catch{continue}
            if($health.pid -eq $proc.Id -and $health.mode -eq 'local-rag'){
                $null=Confirm-StudioService $script:record
                [IO.File]::WriteAllText($state,($script:record|ConvertTo-Json))
                return
            }
        }
        throw '本机服务启动超时，请检查运行环境。'
    }catch{
        if(!$proc.HasExited){[IO.File]::WriteAllText("$dir\stop-$($proc.Id)",'stop')}
        throw
    }
}

function Show-StudioDetails($report){
    Write-StudioLine "  阶段  $script:phase  ·  检测记录  %LOCALAPPDATA%\DavisStudio\$id\logs" Yellow
    if($report){
        Write-StudioLine "  分类  $($report.state)   来源  $($report.source)   文件  $($report.file)"
        Write-StudioLine "  修复方式  模型设置 > 向量检索 > 重新下载或导入本地模型"
    }else{
        Write-StudioLine '  请确认已完整解压、网络可用、磁盘空间充足，且当前用户可写入数据目录。'
    }
}
function Show-StudioResult($report,$reuse){
    $labels=[ordered]@{numpy='NumPy';onnxruntime='ONNX Runtime';tokenizers='Tokenizers';vc='Windows 推理运行库';bge='BGE 模型文件';tokenizer='分词文件'}
    $cloud=$report.state -eq 'cloud'
    if($cloud){
        Write-StudioLine '  [跳过] 已选择云端向量服务，无需本地 BGE。'
    }else{
        foreach($key in $labels.Keys){
            $name=$labels[$key]
            $tag=$report.components.$key
            if($tag -in 'ready','reused'){
                $how=if($reuse -or $tag -eq 'reused'){'已有'}else{'安装完成'}
                Write-StudioLine "  [$how] $name  校验通过" Green
            }else{
                $how=if($tag -eq 'missing'){'缺失'}elseif($tag -eq 'failed'){'未通过'}else{'未完成'}
                Write-StudioLine "  [$how] $name" Yellow
            }
        }
    }
    Write-StudioStep 5 '验证产品运行能力'
    $ok=$report.status -eq 'ready'
    if($cloud){
        if($ok){Write-StudioLine '  [完成] 云端向量配置格式正常，本次没有调用外部服务。' Green}
        else{Write-StudioLine '  [待修复] 请重新检查云端向量地址、模型和密钥。' Yellow}
    }elseif($report.ready){
        if($reuse){Write-StudioLine '  [已有] 本次服务已验证，复用运行状态。' Green}
        Write-StudioLine '  [完成] CPU 推理 · 512 维有效向量 · 语义检索通过' Green
    }else{
        Write-StudioLine "  [暂不可用] $($report.message)" Yellow
        if($report.downloads){
            $last=@($report.downloads)[-1]
            Write-StudioLine "  最近下载  $($last.source)  $($last.file)" Yellow
        }
        Write-StudioLine '  已下载的有效组件会保留，网络恢复后可重试或在模型设置中导入。'
    }
    Write-StudioLine '------------------------------------------------------------'
    $text=if($report.models.textInvalid){'配置待修复'}elseif(!$report.models.textConfigured){'尚未配置（可选）'}elseif($report.models.textVerified){'业务测试已通过'}else{'已保存，待验证'}
    $vector=if($cloud){'云端向量 API'}elseif($report.ready){'本地 BGE 已就绪'}else{'本地 BGE 暂不可用'}
    if($ok){
        Write-StudioLine '  本地运行环境已就绪' Green
        if(!$script:transfer -and ($reuse -or (!$report.downloads -and !$report.installed))){Write-StudioLine '  本次无需重新下载组件。'}
    }else{Write-StudioLine '  基础环境已就绪，向量检索待修复。' Yellow}
    Write-StudioLine "  向量检索       $vector"
    Write-StudioLine "  文本生成 API   $text"
    if($Action -eq 'check'){
        $db=if($report.components.database -eq 'pending'){'尚未初始化，首次启动时创建'}else{'正常'}
        Write-StudioLine "  本地数据库     $db"
        Write-StudioLine '  本次仅检查本机环境，未调用外部模型。'
        if(!$ok){Write-StudioLine '  请双击「启动产品」准备缺失组件，或在模型设置中修复。' Yellow}
    }else{
        Write-StudioLine '  可免费查看示例手册、体验问答及引用定位，也可以查看历史记录。'
        if(!$report.models.textConfigured){Write-StudioLine '  使用自己的资料进行 AI 问答时，请在模型设置中配置文本模型。'}
        Write-StudioLine "  本机地址  $script:url"
    }
}
function Wait-StudioDecision($report){
    if($headless){return 'Enter'}
    $seconds=3
    $keys=@('Enter')
    if($report.status -ne 'ready'){
        $seconds=8
        $keys+=@('S','R','D','Q')
        Write-StudioLine '  [R] 重试  [S] 先进入示例  [D] 查看诊断  [Q] 关闭启动窗口' Yellow
    }
    while($seconds -gt 0){
        Write-Host ("`r  $seconds 秒后自动打开网页，按 [Enter] 立即进入  ") -NoNewline -ForegroundColor Cyan
        $script:live=$true
        $key=Read-StudioKey 1000 $keys
        if($key -eq 'D'){
            Show-StudioDetails $report
            $seconds=8
        }elseif($key){Clear-StudioLine;return $key}
        else{$seconds--}
    }
    Clear-StudioLine
    return 'Enter'
}
function Wait-StudioModel($reuse){
    Write-StudioStep 4 '检查向量检索环境'
    $label=''
    $shown=$false
    $stalled=$false
    $completed=@{}
    $watch=[Diagnostics.Stopwatch]::StartNew()
    $last=$null
    while($true){
        $report=Invoke-StudioApi 'api/environment'
        if($report.pid -ne $script:record.pid -or $report.build -ne $script:record.build){throw '服务已经切换，请重新启动。'}
        if(!$reuse -or $report.busy){
            foreach($file in $report.downloads){
                if($completed[$file.file] -or $file.file -notin $report.verifiedFiles){continue}
                $completed[$file.file]=$true
                $bytes='{0:N2} MiB' -f ($file.receivedBytes/1MB)
                $amount=if($file.totalBytes -gt 0 -and $file.receivedBytes -eq $file.totalBytes){"100%  $bytes"}else{$bytes}
                Write-StudioLine "  [已校验] $($file.file)  $amount" Green
            }
        }
        if(!$report.busy){break}
        $reuse=$false
        if(!$shown -and !$headless -and $Action -eq 'start'){
            Write-StudioLine '  网页已可用。按 [S] 先进入免费示例，后台继续准备。' Cyan
            $shown=$true
        }
        $d=$report.download
        $message=if($d){"$($d.source)  $($d.file)  第 $($d.attempt) 次尝试"}else{$report.message}
        if($message -ne $label){
            Write-StudioLine "  [进行中] $message" Cyan
            $label=$message
            $watch.Restart()
        }
        if($d){
            if($last -ne $d.receivedBytes){$last=$d.receivedBytes;$watch.Restart()}
            Show-StudioProgress $d.receivedBytes $d.totalBytes
        }
        if($watch.Elapsed.TotalSeconds -gt 150){
            if($Action -eq 'start' -and !$stalled){
                $stalled=$true
                $token=(Invoke-StudioApi 'api/settings').token
                $null=Invoke-StudioApi 'api/local-model/cancel' $token
                Write-StudioLine '  准备长时间无进展，已请求取消。可稍后在模型设置中重试。' Yellow
                $watch.Restart()
            }elseif($Action -eq 'start'){
                Write-StudioLine '  任务仍未结束，请在模型设置中检查进度。' Yellow
                Open-StudioPage $true
                return
            }else{throw '当前检查耗时过长，请稍后重新检查。'}
        }
        if($shown -and (Read-StudioKey 1000 @('S')) -eq 'S'){
            Write-StudioLine '  已提前进入示例。后台继续准备，可从网页顶部查看进度。' Green
            Open-StudioPage $true
            return
        }
        if(!$shown){Start-Sleep -Milliseconds 650}
    }
    Show-StudioResult $report $reuse
    if($Action -eq 'check'){return}
    $choice=Wait-StudioDecision $report
    if($choice -eq 'Q'){return}
    if($choice -eq 'R'){
        if($report.state -eq 'cloud'){
            $null=Invoke-StudioApi 'api/environment/check' (Invoke-StudioApi 'api/settings').token
            return 'Retry'
        }
        $token=(Invoke-StudioApi 'api/settings').token
        $now=Invoke-StudioApi 'api/environment'
        if(!$now.busy -and !$now.ready){
            try{$null=Invoke-StudioApi 'api/local-model/install' $token ($now.state -eq 'runtime')}
            catch{
                $now=Invoke-StudioApi 'api/environment'
                if(!$now.busy -and !$now.ready){throw}
            }
        }
        return 'Retry'
    }
    Open-StudioPage ($choice -eq 'S')
}
function Initialize-Studio {
    if($Action -eq 'stop'){Stop-StudioService (Get-CurrentService);return}
    Write-StudioLine '============================================================' Cyan
    Write-StudioLine '  Davis Studio   /   RAG 销售助手   ·   运行环境检测' White
    Write-StudioLine '============================================================' Cyan
    Write-StudioStep 1 '检查电脑环境'
    if(![Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or $env:PROCESSOR_ARCHITEW6432 -eq 'ARM64' -or [Environment]::OSVersion.Version.Major -lt 10){throw '需要 Windows 10 或 11 x64。'}
    Write-StudioLine '  [完成] Windows x64' Green
    if(([IO.DriveInfo]::new([IO.Path]::GetPathRoot($dir))).AvailableFreeSpace -lt 80MB){throw '磁盘剩余空间不足，请清理后重试。'}
    foreach($folder in @($dir,$cache,"$dir\data","$dir\logs","$dir\backups")){New-StudioFolder $folder}
    $probe=Join-Path $dir ([IO.Path]::GetRandomFileName())
    [IO.File]::WriteAllText($probe,'ok')
    [IO.File]::Delete($probe)
    Write-StudioLine '  [完成] 磁盘空间及本机目录读写正常' Green
    $env:STUDIO_BUILD_ID=Get-StudioBuild
    $old=Get-CurrentService
    $script:reuse=[bool]$old
    if($old){
        if($old.build -ne $env:STUDIO_BUILD_ID){throw '检测到另一个版本仍在运行，请先双击原版本的「停止产品」，再启动新版。'}
        if($Action -eq 'prepare'){throw '请停止服务后再准备构建。'}
        Write-StudioLine '  [已有] 检测到运行实例，正在复查。' Green
        $script:record=$old
        $script:url="http://127.0.0.1:$($old.port)/rag/"
        $report=Confirm-StudioService $old
        Write-StudioStep 2 '检查基础运行环境'
        Write-StudioLine "  [已有] Python $($report.versions.python) · SQLite · SSL · PDF 解析正常" Green
        Write-StudioStep 3 '检查本地工作区'
        Write-StudioLine "  [完成] 数据库连接及服务健康检查通过，复用端口 $($old.port)。" Green
        if($Action -eq 'check' -and !$report.busy){
            $null=Invoke-StudioApi 'api/environment/check' (Invoke-StudioApi 'api/settings').token
        }
        return
    }
    Write-StudioLine '  [完成] 当前没有运行中的服务' Green
    Write-StudioStep 2 '准备基础运行环境'
    Initialize-Environment
    if($Action -eq 'prepare'){
        & $exe -B -c "import sys;sys.path.insert(0,'.');import model_assets;model_assets.prepare()"
        if($LASTEXITCODE){throw '本地向量环境准备未通过。'}
        return
    }
    Write-StudioStep 3 '检查本地工作区'
    if($Action -eq 'check'){
        Write-StudioLine '  [离线] 正在检查数据库及本地模型，不启动网页、不下载组件。' Cyan
        $json=& $exe -B -c "import sys;sys.path.insert(0,'.');import environment;environment.offline()"
        if($LASTEXITCODE){throw '离线检测失败，请检查本机数据库及配置。'}
        Write-StudioStep 4 '检查向量检索环境'
        Show-StudioResult ($json|ConvertFrom-Json) $false
        return
    }
    $existing=Test-Path -LiteralPath "$dir\data\knowledge.sqlite"
    Start-StudioService
    $db=if($existing){'已有数据库正常'}else{'数据库已初始化'}
    Write-StudioLine "  [完成] $db · 模型配置已加载 · 网页健康检查通过" Green
}
function Invoke-StudioLauncher {
    if(!$headless -and ![Console]::IsOutputRedirected){
        [Console]::BackgroundColor='Black'
        [Console]::ForegroundColor='Gray'
    }
    while($true){
        $locked=$false
        $mutex=[Threading.Mutex]::new($false,"Local\DavisStudio-$id")
        try{
            try{
                try{$locked=$mutex.WaitOne(120000)}catch [Threading.AbandonedMutexException]{$locked=$true}
                if(!$locked){throw '已有启动操作，请稍后再试。'}
                Initialize-Studio
            }finally{
                if($locked){$mutex.ReleaseMutex()}
                $mutex.Dispose()
            }
            if($Action -eq 'start' -or ($Action -eq 'check' -and $script:reuse)){
                $reuse=$script:reuse
                do{
                    $choice=Wait-StudioModel $reuse
                    $reuse=$false
                }while($choice -eq 'Retry')
            }
            return
        }catch{
            $message=if($_.Exception -is [Management.Automation.RuntimeException] -and $_.Exception.Message -notmatch '[A-Za-z]:\\|[/@]'){$_.Exception.Message}else{'准备失败，请确认已完整解压、有足够磁盘空间及读写权限。'}
            Write-StudioLine "  [失败] $script:phase  $message" Red
            if(Test-Path -LiteralPath "$dir\logs"){
                try{[IO.File]::AppendAllText("$dir\logs\startup.log",((Get-Date -Format s)+' '+$script:phase+' '+$message+[Environment]::NewLine))}catch{}
            }
            if(!$keyboard){exit 1}
            Write-StudioLine '  已完成的下载会保留。 [R] 重试   [D] 查看诊断   [Q] 退出' Yellow
            do{
                $choice=Read-StudioKey -1 @('R','D','Q')
                if($choice -eq 'D'){Show-StudioDetails $null}
            }while($choice -eq 'D')
            if($choice -eq 'Q'){exit 1}
        }
    }
}
$exe="$run\python.exe"
if($MyInvocation.InvocationName -ne '.'){Invoke-StudioLauncher}
