# Auditoria c08dfd8 — 2026-12-15

## Segurança e atualização

`git pull --ff-only` atualizou a branch `audit/functional-phase2-uno-smart-sync`
de `06a526b` para `c08dfd8`. Nenhuma chamada foi feita ao UNO de produção,
nenhum serviço Tailscale foi alterado e o portátil de backup permaneceu intacto.

## Regressão da correção

- `tests/test_uno_basketball_sync.py` + `tests/test_uno_basketball_transport.py`:
  **59 passed** em 1,92 s.
- Casos específicos de transição durante GET e antes de PATCH: **9 passed**;
  quatro tipos de transição (`game-clock`, `shot-clock`, `shot-reset`,
  `SetPeriod`) com timestamps iguais e 1 ms mais novos, além do caso de
  transição já reconhecida.
- O mock confirmou que leituras obsoletas e estados conflitantes não produzem
  PATCH.

## Partida virtual completa

`phase4_continuous_audit.py` agora roda no Windows usando `psutil` quando o
módulo Unix `resource` não existe. Foram simulados 4 períodos de 10 minutos,
2.400 s de jogo, 2.784 s de tempo virtual, 120 interrupções, 448 amostras sem
sinal, 28 recuperações, 100 resets de 14 s e 100 resets de 24 s.

O modelo produziu 695 comandos, terminou em período 4 com placar 96–96 e
latência interna média de 0,00475 ms (p95 0,0082 ms). Sob as perdas extremas
do cenário, o drift virtual foi p95 10,5 s e máximo 595,25 s. Isso é um alerta
do cenário de estresse: o runner virtual não é uma prova de sincronização real
e não inclui OCR, fila real ou HTTP.

O transporte HTTP mock separado exercitou `requests.Session`: 33 chamadas,
3 falhas transitórias (429/500/503) recuperadas, 15 GETs de controle, 7 PATCHes,
7 rodadas de correção, leitura persistente verificada e correções redundantes
evitadas. A duração de período imutável foi rejeitada com 409.

## Tempos por etapa

| Etapa | Medição | Tipo |
|---|---:|---|
| Captura OBS, DirectShow, índice 2 | 30,33 FPS; `read()` ~33,13 ms | hardware real |
| `grab()` OBS | ~0,008 ms | hardware real |
| `retrieve()` OBS | ~33,31 ms | hardware real |
| PP-OCRv6 tiny, CPU, 2 threads | média 3,31 ms; p95 3,76 ms | modelo isolado, entrada sintética |
| Validação/sincronização | média 0,00475 ms; p95 0,0082 ms | simulação virtual |
| Transporte HTTP | 33 chamadas mock; latência de rede não representa produção | mock local |

O arquivo `pipeline_stages_cpu.json` registra captura OBS real e inferência
isolada. A inferência usa o modelo empacotado, mas entrada artificial; não é
uma leitura OCR do placar.

## OBS Virtual Camera

O índice 2 abriu em Any e DirectShow a aproximadamente 30,2–30,3 FPS, com
intervalo mediano de 33,3 ms e sem fila mensurável (`CAP_PROP_BUFFERSIZE=-1`).
Media Foundation não abriu. Sem timestamp fornecido pelo driver (`POS_MSEC=-1`),
a idade absoluta do frame não pode ser calculada; a espera de `retrieve()` é
aproximadamente um período, não uma prova de frames antigos.

## GPU isolada

`onnxruntime-gpu==1.32.0` detectou `CUDAExecutionProvider` e a RTX 4070, mas a
criação de sessão não conseguiu carregar `cublasLt64_13.dll`/cuDNN 9 e caiu para
CPU. O portátil continua CPU-only. Não foram instalados runtimes CUDA/cuDNN no
sistema nem alterada a instalação de produção.

## Formatação/CI

Os três scripts de auditoria foram verificados com Ruff: `ruff check` sem erros
e `ruff format --check` aprovado. A correção de compatibilidade Windows foi
limitada ao script de auditoria, não ao pipeline do produto.

## Conclusão operacional

`c08dfd8` está validado contra transições obsoletas durante GET e antes de PATCH.
A prioridade de estabilidade dos cronômetros está atendida nos testes locais;
nenhuma correção adicional foi aplicada ao produto. As medições físicas da OBS
foram boas (~30 FPS); os resultados do jogo completo e HTTP são simulações e
estão explicitamente separados neste relatório.
