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

## Correção do simulador e cenário curto

Após a revisão, o harness foi corrigido para:

- aplicar `PUT` e `PATCH` ao estado persistente do mock;
- devolver no `GET /control` os campos de composição exigidos por `uno_content`;
- manter relógios independentes, mas avançados em tempo real coerente com o worker;
- tornar a perda e a recuperação de sinal atingíveis;
- permitir `--period-seconds` e `--rates` para validar primeiro um cenário curto.

O cenário curto de 1 s por período foi executado nas taxas 5,4, 9,1 e 15
leituras/s, com sincronização direta ligada e desligada. Foram observados
desvios médios entre **0,53 e 0,56 s**, P95 entre **0,93 e 1,00 s** e máximos
entre **0,93 e 1,00 s**. No modo direto houve 4 GETs e latência do handler
HTTP inferior a 1,4 ms; sem o modo direto não houve GET/PATCH opcional. Esse
resultado é uma validação curta do fluxo, não uma partida completa.

O arquivo `integrated_sync_short.json` contém os dados brutos. A execução
completa permanece deliberadamente pendente: em tempo real levaria cerca de
40 minutos por combinação e não deve ser acelerada com relógios incompatíveis.

## CUDA/cuDNN isolados

Foi tentada instalação somente em `audit_artifacts/2026-12-15/gpu_runtime`,
sem alterar `.audit-venv` ou produção. O instalador iniciou o download do
cuDNN 9 para CUDA 13, mas foi interrompido antes da instalação por causa do
tamanho/tempo e não deixou runtime instalado. A sessão anterior do
`onnxruntime-gpu` continua sem as DLLs CUDA necessárias; portanto não há
medição PP-OCR RTX válida nesta rodada.

Nenhuma alteração de produto foi aplicada nesta rodada.

## Reexecução em `2e42b09`

O pull foi aplicado por fast-forward até `2e42b09`. O cenário de 60 s por
configuração (quatro períodos reduzidos de 15 s, total de 60 s), OCR a 9,1/s,
foi repetido em tempo real coerente.

Sem sincronização direta: média **1,44 s**, P95 **4,09 s**, máximo **4,36 s**.
Com sincronização direta: média **0,95 s**, P95 **3,25 s**, máximo **3,77 s**.
O modo direto reduziu a média em aproximadamente 34% e o P95 em 21%, sem
alterar a duração-base de 600 s do relógio de jogo ou 24 s do shot clock.

Foram introduzidas divergências de 1, 2 e 5 s nos períodos 1, 3 e 4. A perda
de sinal gerou 36 amostras e a fase de recuperação 18 amostras. O modo direto
registrou 8 GETs e 2 PATCHes aplicados; os valores persistidos antes/depois
foram registrados em `patch_events` no JSON. Exemplos: período 3, 9,218 s →
7,000 s decorridos; período 4, 8,625 s → 4,000 s decorridos. O shot clock não
foi sobrescrito quando o PATCH alterou apenas o relógio de jogo.

O critério de recuperação efetiva abaixo de 0,5 s ainda teve **zero ocorrências**
em ambos os modos. Por isso o teste de cinco minutos não foi iniciado: a
redução de divergência é satisfatória, mas a recuperação completa ainda não é.

## Revalidação solicitada — 60 s por configuração

O mock foi corrigido novamente: `MatchTime.value` e `ShotTime.value` agora são
mantidos como tempo decorrido, a duração-base continua 600/24 s, e a leitura
da divergência converte o estado persistente para tempo restante. O fluxo usa
`UNOAPI.update_basketball` e o worker real.

Com OCR de 9,1 leituras/s e 15 s por período (60 s totais em quatro períodos),
o modo direto desligado produziu 10 PUTs e 0 PATCH; o modo ligado produziu
10 PUTs, 9 GETs e **8 PATCHes efetivamente recebidos pelo mock**. Isso comprova
o caminho GET/PATCH, mas não comprova recuperação efetiva: o critério de
reancoragem abaixo de 0,5 s teve zero ocorrências em ambos os modos.

Resultados do modo desligado: média 1,09 s, mediana 1,14 s, P95 1,21 s,
P99 1,96 s, máximo 1,96 s. Modo direto: média 2,89 s, mediana 1,17 s,
P95 7,84 s, P99 7,86 s, máximo 7,86 s. A divergência direta maior após PATCH
é uma falha ainda reproduzível do cenário de recuperação, não uma aprovação.

A perda de sinal foi atingida (36 amostras) e a fase de recuperação foi
observada (18 amostras), mas a recuperação efetiva não foi atingida. Portanto
o requisito de evidência completa ainda está pendente e não foi mascarado por
uma conclusão positiva.
