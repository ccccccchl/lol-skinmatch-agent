param([ValidateSet('status','pause','resume')] [string]$Action='status')
$ErrorActionPreference='Stop'
$runtime=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..\运行'))
$flag=Join-Path $runtime '暂停采集.txt'
$state=Join-Path $runtime '状态.json'
$log=Join-Path $runtime '运行日志.txt'
if($Action -ne 'status'){[IO.Directory]::CreateDirectory($runtime) | Out-Null}
$info=if(Test-Path -LiteralPath $state){Get-Content -LiteralPath $state -Raw -Encoding UTF8 | ConvertFrom-Json}
$active=if($info.pid){Get-CimInstance Win32_Process -Filter "ProcessId=$($info.pid)" | Where-Object {$_.CommandLine -match 'collect\.py'}}
$formState=Join-Path $runtime '形态补采/状态.json'
$forms=if(Test-Path -LiteralPath $formState){Get-Content -LiteralPath $formState -Raw -Encoding UTF8 | ConvertFrom-Json}
$formActive=if($forms.pid){Get-CimInstance Win32_Process -Filter "ProcessId=$($forms.pid)" | Where-Object {$_.CommandLine -match 'forms\.py'}}
switch($Action){
    'pause' {
        Set-Content -LiteralPath $flag -Value '暂停' -Encoding UTF8
        Write-Output '已请求暂停，当前导出结束后生效。'
    }
    'resume' {
        if($formActive){Write-Output '形态补采仍在运行，未启动全库采集。';return}
        if(Test-Path -LiteralPath $flag){Remove-Item -LiteralPath $flag}
        if($active){Write-Output '采集程序正在运行。';return}
        $env:PYTHONUTF8='1'
        $env:PYTHONUNBUFFERED='1'
        $worker=Start-Process -FilePath (Get-Command uv).Source -WorkingDirectory $PSScriptRoot -ArgumentList @('run','--script','collect.py') -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtime '.stdout.log') -RedirectStandardError (Join-Path $runtime '.stderr.log')
        Write-Output "已启动后台采集，启动进程 $($worker.Id)"
    }
    'status' {
        if($forms){
            if($formActive){Write-Output '形态补采正在运行'}else{Write-Output '形态补采未运行，以下为上次记录'}
            $forms | Format-List
            $formLog=Join-Path $runtime '形态补采/运行日志.txt'
            if(Test-Path -LiteralPath $formLog){Get-Content -LiteralPath $formLog -Encoding UTF8 -Tail 5}
        }
        if($active){Write-Output '原皮主采集正在运行'}else{Write-Output '原皮主采集未运行，以下为上次记录'}
        $info | Format-List
        if(Test-Path -LiteralPath $log){Get-Content -LiteralPath $log -Encoding UTF8 -Tail 5}
    }
}
