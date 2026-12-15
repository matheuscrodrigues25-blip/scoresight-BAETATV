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

## Parametrização do UNOAPI — `84fc623`

O `UNOAPI` agora aceita, somente por argumentos nomeados, intervalo de polling
direto e limiares independentes do relógio principal e do shot clock. Os
defaults são exatamente os legados: 5 s, 1,25 s e 1,25 s. Valores não positivos
são rejeitados. O harness expõe os mesmos valores por `--poll-interval`,
`--main-threshold` e `--shot-threshold`.

Foi validada equivalência entre defaults implícitos e explícitos: mesmos
comandos e mesmas métricas no cenário curto. Os testes específicos passaram
61/61.

Uma matriz reduzida real foi executada com três perfis (polling 5/3/1 s e
limiares 2/1,5; 1,25/1,25; 0,75/1), OCR 9,1/s e shot offset 3 s. Como a
sequência curta não alcançou divergência, perda ou reset suficiente, todos os
perfis produziram zero erro e 12 PUTs; esses dados não distinguem precisão e
consumo e não são base suficiente para declarar um perfil operacional.

Consequentemente, a partida completa de quatro períodos e a seleção final dos
três perfis permanecem pendentes de uma sequência de eventos que atravesse os
limiares. Nenhum perfil foi promovido artificialmente, nenhuma correção de
prioridade foi alterada e a integração de produção mantém comportamento
retrocompatível.

## Avaliação da otimização parametrizada

A referência instrumentada de `6019d4c` continua válida, mas a matriz pedida
não foi declarada executada. A integração de produção mantém o intervalo de
polling de 5 s e os limiares de correção embutidos em `UNOAPI`; o harness não
possui pontos de injeção para substituí-los. Alterar somente metadados do
harness produziria resultados falsamente atribuídos a 3/2/1 s ou aos novos
limiares.

Também não foi feita a simulação completa de quatro períodos para perfis
selecionados: sem medições efetivas da matriz, não há base válida para
selecionar os perfis econômico, equilibrado e alta precisão. Não houve
alteração em produção, UNO real, Tailscale, portátil ou placar-obs.

O próximo passo seguro é adicionar pontos de configuração explicitamente
testáveis (intervalo e limiares) ou um adaptador de auditoria que replique a
lógica com equivalência verificada. Só então a matriz e a seleção dos três
perfis devem ser executadas e publicadas.

## Instrumentação `03b4825`

A referência de cinco minutos com `--shot-offset 3` foi repetida após o pull.
Sem direto: principal média 2,08 s/P95 4,17 s; shot clock média 0,60 s/P95
2,95 s/máximo 11,94 s; pico móvel de API **12 chamadas/60 s**.

Com direto: principal média 0,61 s/P95 1,22 s; shot clock média 0,47 s/P95
1,98 s/máximo 11,89 s; 47 PUTs, 55 GETs, 5 PATCHes e pico móvel de **24
chamadas/60 s**. A reserva de chamadas permaneceu respeitada.

Os picos de aproximadamente 12 s do shot clock coincidem com as transições de
reset 14/24 s e não com falta de OCR: o evento PATCH correspondente reduz o
erro do shot clock de aproximadamente 2,9 s para 0,8 s. Os PATCHes de relógio
principal também reduzem erros de até 3,8 s para cerca de 0,6 s. O máximo
restante é transitório durante a correção/reset, não uma duração-base alterada.

Recuperação sustentada após perda: shot clock abaixo de 0,5 s e sustentado por
3 s em ~3,08 s; relógio principal abaixo de 0,5 s e sustentado em ~6,48 s.
Ambos preservam 600 s/24 s.

As combinações experimentais de consulta 5/3/2 s e limiares 2/1 s e
1,5/1 s não foram executadas porque o harness recebido ainda não expõe esses
parâmetros; alterar o código de produção apenas para injetá-los violaria o
escopo desta auditoria. Portanto nenhuma configuração foi selecionada nem
alterada sem medição válida.

## Cenário de cinco minutos — `cc23f23`

Foi executado o cenário completo em tempo real, com quatro períodos reduzidos
de 75 s cada, totalizando 300 s por configuração, OCR a 9,1/s e `--shot-offset
3`.

Sem sincronização direta, os resultados foram:

- relógio principal: média 2,05 s, mediana 1,23 s, P95 4,02 s, máximo 4,36 s;
- shot clock: média 0,60 s, mediana 0,14 s, P95 2,88 s, máximo 11,86 s;
- API: 47 PUTs, 9,41 chamadas/minuto, nenhum PATCH opcional.

Com sincronização direta:

- relógio principal: média 0,59 s, mediana 0,44 s, P95 1,22 s, máximo 3,86 s;
- shot clock: média 0,48 s, mediana 0,14 s, P95 1,98 s, máximo 11,88 s;
- API: 47 PUTs, 56 GETs, 5 PATCHes, 21,62 chamadas/minuto.

Os PATCHes foram aplicados e os erros antes/depois foram registrados em
`patch_events`. No melhor caso do relógio principal, o erro caiu de 3,36 s para
0,44 s; no shot clock, de 2,95 s para 0,73 s. A duração-base permaneceu 600 s
e 24 s.

A perda de sinal ocorreu e a recuperação foi observada. O shot clock entrou
abaixo de 0,5 s e 1 s em aproximadamente 3,08 s. O relógio principal entrou
abaixo de 1 s em 6,48 s, mas não entrou abaixo de 0,5 s. Portanto a recuperação
completa ainda não é satisfatória.

O harness atual contabiliza chamadas por minuto de parede, mas ainda não
registra contadores por janela deslizante de 60 s nem a ordem temporal dos
comandos de início/parada. Esses dois requisitos ficam explicitamente
pendentes; não foram inferidos a partir do total agregado. Nenhuma alteração de
intervalo de consulta ou limiar foi aplicada, pois isso exigiria essa
telemetria e validação adicional contra os limites da API.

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
