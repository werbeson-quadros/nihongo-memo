# Instalador do Irodori-TTS para o Nihongo MEMO
# Baixa o Irodori-TTS (github.com/Aratako/Irodori-TTS), instala as dependencias com o uv,
# baixa o modelo Irodori-TTS-v5-Small e cria o banco de vozes japonesas.
$ErrorActionPreference = 'Continue'
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$dir  = Join-Path $base 'irodori'
$repo = Join-Path $dir 'Irodori-TTS'
New-Item -ItemType Directory -Force $dir | Out-Null

function Passo($t) { Write-Host ''; Write-Host "== $t ==" -ForegroundColor Cyan }
function Falhou($t) { Write-Host ''; Write-Host "ERRO: $t" -ForegroundColor Red; exit 1 }

Write-Host 'Irodori-TTS para o Nihongo MEMO' -ForegroundColor Green
Write-Host 'Vai baixar cerca de 10 GB (PyTorch + modelo). Pode levar bastante tempo na primeira vez.'

# 1) placa de video
Passo '1/5 Verificando a placa de video'
$gpu = ''; $vram = 0
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $l = (& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
    if ($l) { $p = $l -split ','; $gpu = $p[0].Trim(); $vram = [int]($p[1].Trim()) }
}
if ($gpu) {
    Write-Host "Placa NVIDIA: $gpu ($vram MB)"
    $extra = 'cu128'
    if ($vram -lt 6000) {
        Write-Host 'Aviso: menos de 6 GB de memoria de video. O Irodori v5 usa uns 5 GB; pode faltar memoria.' -ForegroundColor Yellow
    }
} else {
    Write-Host 'Nenhuma placa NVIDIA encontrada.' -ForegroundColor Yellow
    Write-Host 'Sem placa de video o Irodori roda no processador e leva MINUTOS para cada frase (inviavel para o modo Escuta).' -ForegroundColor Yellow
    Write-Host 'Sem ele, o app continua usando as vozes do navegador normalmente.'
    $r = Read-Host 'Instalar mesmo assim no modo CPU? (s/N)'
    if ($r -notmatch '^[sS]') { exit 1 }
    $extra = 'cpu'
}

# 2) uv (gerenciador de Python usado pelo Irodori)
Passo '2/5 Verificando o uv'
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'Instalando o uv (astral.sh)...'
    powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Falhou 'nao consegui instalar o uv. Veja https://docs.astral.sh/uv/' }
}
& uv --version

# 3) codigo do Irodori-TTS
Passo '3/5 Baixando o Irodori-TTS'
if ((Test-Path $repo) -and -not (Test-Path (Join-Path $repo 'infer.py'))) { Remove-Item -Recurse -Force $repo }
if (-not (Test-Path (Join-Path $repo 'infer.py'))) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $zip = Join-Path $dir 'irodori.zip'
    Invoke-WebRequest 'https://github.com/Aratako/Irodori-TTS/archive/refs/heads/main.zip' -OutFile $zip -UseBasicParsing -ErrorAction Stop
    $tmp = Join-Path $dir '_extraindo'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive $zip -DestinationPath $tmp -Force -ErrorAction Stop
    $pasta = Get-ChildItem $tmp -Directory | Select-Object -First 1
    Move-Item $pasta.FullName $repo -ErrorAction Stop
    Remove-Item -Recurse -Force $tmp; Remove-Item $zip
    Write-Host 'Codigo baixado.'
} else { Write-Host 'Ja estava baixado.' }

# 4) dependencias (PyTorch etc.)
Passo "4/5 Instalando as dependencias ($extra)"
Push-Location $repo
try {
    & uv sync --extra $extra
    if ($LASTEXITCODE -ne 0) { Falhou 'uv sync falhou (veja as mensagens acima)' }
    $cuda = (& uv run --no-sync python -c "import torch; print(int(torch.cuda.is_available()))").Trim()
    Write-Host "PyTorch com GPU: $cuda"
    if ($extra -eq 'cu128' -and $cuda -ne '1') {
        Write-Host 'Aviso: o PyTorch nao enxergou a placa. Atualize o driver da NVIDIA e rode este instalador de novo.' -ForegroundColor Yellow
    }

    # 5) modelo + vozes
    Passo '5/5 Baixando o modelo Irodori-TTS-v5-Small e criando as vozes'
    $env:PYTHONIOENCODING = 'utf-8'; $env:PYTHONUTF8 = '1'
    & uv run --no-sync python (Join-Path $base 'irodori_worker.py') --repo $repo --vozes (Join-Path $dir 'vozes') --preparar
    if ($LASTEXITCODE -ne 0) { Falhou 'nao consegui gerar as vozes (veja as mensagens acima)' }
} finally { Pop-Location }

$info = @{ gpu = $gpu; vram_mb = $vram; cuda = ($cuda -eq '1'); extra = $extra; instalado = (Get-Date -Format s) }
$info | ConvertTo-Json | Set-Content (Join-Path $dir 'pronto.json') -Encoding UTF8
Write-Host ''
Write-Host 'Pronto! Feche e abra de novo o iniciar.bat e recarregue a pagina.' -ForegroundColor Green
Write-Host 'No app: botao de voz (alto-falante no topo) para escolher a voz do Irodori.'
