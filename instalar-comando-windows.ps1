# Deixa ligados, sempre que voce entrar no Windows, o comando /rodar do Telegram e a varredura
# de 30 em 30 minutos (que so avisa quando acha preco menor).
# Copia o programa para uma pasta fixa; rode de novo para atualizar o codigo ou o config.json de la.
# Uso:       powershell -ExecutionPolicy Bypass -File .\instalar-comando-windows.ps1
# Desligar:  Get-ScheduledTask VigiaPassagens* | Stop-ScheduledTask -PassThru | Unregister-ScheduledTask -Confirm:$false
param([string]$Destino = "$env:USERPROFILE\VigiaPassagens", [int]$Minutos = 30)
$ErrorActionPreference = "Stop"
$Tarefa = "VigiaPassagensComando"
$Varredura = "VigiaPassagensVarredura"
$Pasta = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path "$Pasta\config.json")) { throw "Nao achei config.json em $Pasta." }
foreach ($t in $Tarefa, $Varredura) {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $t }
}

New-Item -ItemType Directory -Force -Path "$Destino\data" | Out-Null
if ($Pasta -ne (Resolve-Path $Destino).Path) {
    foreach ($f in "comandos.py", "vigia.py", "search_utils.py", "requirements.txt", "config.json") {
        Copy-Item "$Pasta\$f" $Destino -Force
    }
}

if (-not (Test-Path "$Destino\.venv\Scripts\pythonw.exe")) {
    py -3 -m venv "$Destino\.venv"
    if ($LASTEXITCODE) { throw "Nao consegui criar o ambiente Python." }
}
& "$Destino\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "$Destino\requirements.txt"
if ($LASTEXITCODE) { throw "Nao consegui instalar as dependencias." }

$Acao = New-ScheduledTaskAction -Execute "$Destino\.venv\Scripts\pythonw.exe" -Argument "comandos.py ouvir" -WorkingDirectory $Destino
# O segundo gatilho religa o programa se ele cair; enquanto estiver rodando, e ignorado (IgnoreNew).
$Gatilhos = @(
    (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"),
    (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5))
)
$Config = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $Tarefa -Action $Acao -Trigger $Gatilhos -Settings $Config -Force `
    -Description "Espera o comando /rodar no Telegram (vigia de passagens)" | Out-Null
Start-ScheduledTask -TaskName $Tarefa

$Acao = New-ScheduledTaskAction -Execute "$Destino\.venv\Scripts\pythonw.exe" -Argument "comandos.py vigiar" -WorkingDirectory $Destino
$Gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $Minutos)
$Config = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $Varredura -Action $Acao -Trigger $Gatilho -Settings $Config -Force `
    -Description "Procura passagens e avisa no Telegram so quando acha preco menor (vigia de passagens)" | Out-Null

Write-Host "OK. O comando do Telegram e a varredura (a cada $Minutos minutos) estao ligados e voltam sozinhos com o Windows."
Write-Host "Pasta: $Destino (registro em data\vigia.log)"
