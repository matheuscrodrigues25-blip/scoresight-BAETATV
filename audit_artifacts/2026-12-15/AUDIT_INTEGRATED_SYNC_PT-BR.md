# Auditoria integrada de sincronização — 2026-12-15

## Atualização

`git pull --ff-only` atualizou a branch até `99404f0`. Nenhum endpoint UNO real,
serviço Tailscale ou portátil foi modificado.

## Classificação da divergência anterior

O máximo de **595,25 s** foi localizado no arquivo
`c08dfd8/continuous/clock_samples.json`, no instante virtual 696,25 s:

- amostra anterior: período 1, fonte 0:00, mock 0:04,75;
- amostra de transição: período 2, fonte já em 10:00, mock ainda em 0:04,75;
- amostra seguinte: período 2, mock reancorado para 10:00, divergência 0.

Classificação: **artefato transitório de troca de período do runner**, não atraso
persistente do sincronizador. O P95 de 10,5 s inclui perdas/interrupções e
amostras de transição misturadas ao período normal; não deve ser comparado
diretamente com latência física de transmissão.

## Regressão real do código

Após o pull, `tests/test_uno_basketball_sync.py` e
`tests/test_uno_basketball_transport.py` passaram **59/59**. Os nove testes
específicos de transição durante GET e antes de PATCH passaram, cobrindo
`game-clock`, `shot-clock`, `shot-reset`, `SetPeriod`, timestamps iguais e
timestamps 1 ms mais novos.

## Tentativa integrada nova

Foi criado `audit_artifacts/integrated_sync_audit.py`, conectando o
`BasketballSync` real, `UNOAPI`/`OutputWorker` real e um servidor HTTP local.
O primeiro ensaio mostrou que o simulador acelerado media divergência enquanto
os comandos ainda estavam na fila, produzindo picos artificiais. Foi aplicada
uma correção no harness para aguardar a fila após comandos, mas a execução de
2.400 s virtuais ficou bloqueada no ciclo de espera do worker; foi interrompida.

Esse ensaio é classificado como **inconclusivo**, não como falha do produto.
Os números gerados antes da correção do harness não são publicados como
medição válida de sincronização.

## Medições físicas e GPU

As medições físicas anteriores permanecem válidas: OBS Virtual Camera em
aproximadamente 30,2–30,3 FPS, `retrieve()` ~33,3 ms. A RTX 4070 foi detectada
por `onnxruntime-gpu`, mas a sessão CUDA exigiu `cublasLt64_13.dll`/cuDNN 9
ausentes; nenhuma DLL foi instalada no ambiente de produção.

## Próxima correção necessária

Para medir fila, HTTP e recuperação em uma partida completa é necessário um
relógio de teste injetável também no `OutputWorker`/rate limiter, ou executar a
simulação em tempo físico. Sem isso, misturar tempo virtual do sincronizador
com `time.monotonic()` real do worker cria exatamente os falsos atrasos que esta
auditoria identificou.

Nenhuma alteração de produto foi aplicada nesta rodada.
