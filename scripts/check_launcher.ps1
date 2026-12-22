# Exercise decisions without opening a browser, touching a profile or sleeping.
$ErrorActionPreference='Stop'
$env:STUDIO_NO_BROWSER='1'
. (Join-Path (Split-Path $PSScriptRoot) 'studio.ps1')
$headless=$false
$script:requests=@()
$script:url='http://127.0.0.1:4611/rag/'
$script:record=@{pid=123;build='test'}
$script:keys=[Collections.Queue]::new()
function Read-StudioKey($ms,$keys){
    $script:polls++
    if($script:keys.Count){
        $pressed=$script:keys.Dequeue()
        if($pressed -notin $keys){throw "Unexpected shortcut: $pressed"}
        return $pressed
    }
}
function Start-Process($FilePath){$script:requests+=$FilePath}
function Confirm-StudioService($record){$script:validated++}
function Invoke-StudioApi($route,$token,$repair){
    if($route -eq 'api/environment'){return $script:fixture}
    if($route -eq 'api/settings'){return @{token='fixture'}}
    if($route -eq 'api/local-model/install' -and $token -eq 'fixture'){$script:repairs++;return}
    throw "Unexpected request: $route"
}
function Assert-StudioCase($condition,$name){if(!$condition){throw "Failed: $name"}}
$script:fixture=@{pid=123;build='test';status='ready';ready=$true;state='ready';models=@{};components=@{}}
$script:polls=0
$answer=Wait-StudioDecision $fixture
Assert-StudioCase ($answer -eq 'Enter' -and $polls -eq 3) 'three second default'
$script:keys.Enqueue('Enter')
$answer=Wait-StudioDecision $fixture
Assert-StudioCase ($answer -eq 'Enter' -and $polls -eq 4) 'enter shortcut'
$fixture.status='limited'
$fixture.ready=$false
$fixture.state='network'
$script:polls=0
$answer=Wait-StudioDecision $fixture
Assert-StudioCase ($answer -eq 'Enter' -and $polls -eq 8) 'eight second fallback'
$script:keys.Enqueue('D')
$script:keys.Enqueue('Q')
$answer=Wait-StudioDecision $fixture
Assert-StudioCase ($answer -eq 'Q' -and !$requests) 'diagnose then quit'
$script:keys.Enqueue('R')
$answer=Wait-StudioModel $false
Assert-StudioCase ($answer -eq 'Retry' -and $repairs -eq 1) 'single repair'
$fixture.busy=$true
$fixture.download=@{file='model.onnx';receivedBytes=68;totalBytes=100;source='fixture';attempt=1}
$script:keys.Enqueue('S')
Wait-StudioModel $false
Open-StudioPage
Assert-StudioCase ($validated -eq 1 -and $requests.Count -eq 1 -and $requests[0] -eq "$url#example") 'S opens once only after confirming health'
$headless=$true
$script:polls=0
$answer=Wait-StudioDecision $fixture
Assert-StudioCase ($answer -eq 'Enter' -and !$polls) 'headless mode'
Write-Host 'Launcher shortcuts, health, countdown and browser handoff OK'
