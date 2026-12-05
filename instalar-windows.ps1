# Instala o vigia de passagens no Windows e agenda no Agendador de Tarefas.
# Uso (PowerShell, dentro da pasta):  powershell -ExecutionPolicy Bypass -File .\instalar-windows.ps1 [-Horas 3]
param([int]$Horas = 3)
$ErrorActionPreference = "Stop"
$Pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Pasta

Write-Host "-> Criando ambiente Python em $Pasta\.venv"
if (-not (Test-Path ".venv\Scripts\python.exe")) { py -3 -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q --upgrade pip
& .venv\Scripts\python.exe -m pip install -q -r requirements.txt
New-Item -ItemType Directory -Force -Path data | Out-Null
if (-not (Test-Path "config.json")) { Copy-Item config.exemplo.json config.json; Write-Host "-> Criei config.json a partir do exemplo: edite suas rotas." }

$Acao = New-ScheduledTaskAction -Execute "$Pasta\.venv\Scripts\pythonw.exe" -Argument "`"$Pasta\vigia.py`"" -WorkingDirectory $Pasta
$Gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours $Horas)
$Config = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "VigiaPassagens" -Action $Acao -Trigger $Gatilho -Settings $Config -Force | Out-Null

Write-Host "OK. Agendado a cada $Horas hora(s); a primeira checagem roda em 1 minuto."
Write-Host "Para parar: Unregister-ScheduledTask -TaskName VigiaPassagens -Confirm:`$false"
