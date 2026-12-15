# Candidato de liberação — auditoria UNO

Referência: `aca18fb` — branch `audit/functional-phase2-uno-smart-sync`.

## Ambiente

O ambiente isolado `.release-venv` foi criado com Python 3.12 e os arquivos
oficiais `requirements-dev.txt` e `requirements-win.txt`. `tesserocr` foi
instalado separadamente porque o marcador dos requirements não cobre Python
3.12 neste Windows.

Suíte completa: **2243 passed, 46 skipped**. Os skips são modelos PP-OCR,
VLM/WinRT opcionais, extensão nativa de enumeração e testes de ambiente.
Ruff passou.

## Matriz de cinco minutos

Cada configuração executou quatro períodos de 75 s, 9,1 leituras/s e shot
offset de 3 s, com direto ligado e desligado. O melhor compromisso medido foi
o default econômico `poll=5, main=1,25, shot=1,25`: média principal 0,57 s,
P95 1,20 s, média shot 0,47 s, P95 1,97 s, 108 chamadas totais e pico móvel
de 24/60 s no modo direto.

O perfil equilibrado `3/1,25/1,25` reduziu o P95 do shot para 1,20 s, mas subiu
para 138 chamadas e pico 31/60 s. O perfil `2/1/1` reduziu a média principal
para 0,65 s, com 179 chamadas e pico 39/60 s. Os perfis com limiar 0,75
consumiram 180–196 chamadas, sem ganho proporcional. O default de 5 s foi
selecionado para operação real por preservar mais reserva de API.

## Limitação operacional

A partida completa de quatro períodos de 10 minutos não foi executada nesta
rodada: o cenário real exigiria 40 minutos por configuração e a matriz já foi
executada em tempo de parede real. Não há resultado de partida completa para
publicar ou usar como aprovação. O candidato fica restrito à validação offline
e não substitui a versão de produção.

## Procedimento de validação real

1. Manter o portátil aprovado e o arquivo de configuração de produção intactos.
2. Testar primeiro com UNO de homologação ou mock local, nunca com o endpoint
   real sem janela autorizada.
3. Usar `poll=5`, limiares `1,25/1,25`, e observar chamadas móveis de 60 s,
   resets 14/24, início/parada e recuperação por pelo menos um período.
4. Registrar os artefatos JSON e comparar com a referência antes de qualquer
   transmissão.
5. Para retorno, encerrar o candidato e iniciar o portátil de backup aprovado;
   nenhum arquivo de produção é sobrescrito.

## Empacotamento Windows

O ambiente permite preparar dependências de build (`requirements-build.txt`),
mas não foi gerado um executável nesta rodada: a compilação baixa modelos
PP-OCR e deve seguir o workflow oficial `.github/workflows/build.yml`. O
procedimento reproduzível é executar esse workflow na branch, usando o artefato
`scoresight-<versão>-windows-x64-portable.zip` como novo candidato separado do
 backup.

Nesta sessão não há `gh` autenticado nem operação de dispatch Actions exposta.
O workflow não foi falsamente marcado como executado e nenhum link de download
foi inventado; o HEAD remoto foi confirmado após o push da branch.

## Latência de captura e transições

Na captura física OBS Virtual Camera (índice 2), OpenCV entregou 30,2 FPS em
640x480, com `read()` ~33,1 ms e `grab()` ~0,006 ms; DirectShow também entregou
30,2 FPS e MSMF não abriu. Isso comprova que a limitação de 15,3 FPS não é do
driver/OpenCV direto. A tentativa de reduzir a confirmação de início para um
único decremento foi rejeitada pelos testes: ela permitia falsos reinícios após
um único salto/manual edit. O comportamento seguro foi preservado.

O próximo passo para reduzir a latência sem falsa transição é uma confirmação
adaptativa baseada em cadência já estabelecida, com testes de interrupções
isoladas e consecutivas; nenhuma alteração não comprovada foi enviada nesta
rodada.

## Exportação operacional de captura

Na branch `audit/start-stop-latency-84be490`, `TimerThread` exporta métricas
JSON quando `SCORESIGHT_CAPTURE_METRICS` aponta para um arquivo, a cada ~5 s e
novamente ao encerrar. As séries são limitadas às últimas 600 amostras e
incluem `read_ms`, `read_lock_wait_ms`, `process_ms`, `ocr_age_ms`,
`preview_ms` e `sleep_ms`. A espera do mutex vem do
`OpenCVVideoCaptureWithSettings`, não de um atributo duplicado no thread.

Exemplo no PowerShell:

```powershell
$env:SCORESIGHT_CAPTURE_METRICS = "$pwd\capture-metrics.json"
$env:SCORESIGHT_NATIVE_CAMERA_PACING = "1"
.\scoresight.exe
```

O arquivo pode ser copiado após a execução sem acessar UNO/Tailscale. O novo
teste de exportação confirma limite de memória e conteúdo do contrato.

## Instrumentação adicional — branch `audit/start-stop-latency-84be490`

`CameraThread` agora registra, por amostra, tempo de leitura, espera do mutex,
processamento, idade na entrega ao OCR e sleep de pacing. A medição preserva o
`OcrWorker` de thread independente e continua descartando frames enquanto o
worker está ocupado. A tentativa de reordenar os alvos para priorizar relógios
foi revertida porque alterava a ordem pública dos resultados e quebrou o teste
de snapshot; não foi enviada como otimização.

Na captura física OBS índice 2, OpenCV direto confirmou 30,2 FPS em Any e
DirectShow. A discrepância de ~15,3 FPS do aplicativo ainda precisa de uma
medição dentro de uma instância GUI real para atribuir o custo a preview,
transformação ou pacing; não há correção funcional comprovada nesta rodada.
