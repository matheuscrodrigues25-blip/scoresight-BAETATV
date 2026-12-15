# Auditoria funcional do ScoreSight-BAETATV

Data da execução: 14/12/2026. Ambiente: Cloud Linux, Python 3.13.18, commit `c4bf838b04297d589a19a7c6c102a88fad5bf927`, versão `0.5.0`. Branch: `audit/functional-scoresight-2026-12-14`.

## Escopo e baseline

O baseline foi registrado antes da criação dos artefatos: 2205 testes coletados; Ruff passou; compilação da UI passou. A suíte existente terminou com **2155 passed, 50 skipped, 2 warnings** em 155,87 s. O E2E oficial, executando o aplicativo real com vídeo sintético e Tesseract, passou: HTTP `/json`, CSV, XML, arquivos `.txt`, overlay, SSE, API de saída, persistência, encerramento e sequência 0→1→2.

## Fixture de basquete

`basketball_simulator.py` gera um AVI MJPEG 960×540 a 12 fps e `ground_truth.json`. A partida é comprimida temporalmente para tornar a auditoria executável, mas contém quatro períodos, placares de 1/2/3 pontos, faltas, relógio de 24 s, alterações de período, reflexos, desfoque, iluminação reduzida e quadros de perda de sinal. A execução gerou 644 frames, 64 eventos de pontuação e **320 interrupções/retomadas**.

## Resultados

| Área | Resultado | Evidência |
|---|---|---|
| Suíte existente | APROVADO | 2155 passed / 50 skipped |
| E2E real do aplicativo | APROVADO | `baseline/e2e-tesseract.json` |
| OCR no cenário robusto | REPROVADO | 82 exatas, 113 incorretas, 0 vazias; acurácia 42,05% |
| Confusão `1`/`\|` | NÃO OBSERVADA | 0 ocorrências nesta amostra |
| UNO sem API externa | APROVADO | servidor mock local, 6 chamadas, coalescência e HTTP 500 exercitados |
| Métrica de chamadas UNO em partida | LIMITADA | cenário acelerado; o worker espaçou chamadas em ~600 ms |
| P95/P99 OCR | NÃO MEDIDO | o runner atual mede correção, não duração por leitura |
| CPU/memória | NÃO EXECUTADO | requer instrumentação adicional do processo completo |

O baixo resultado do OCR robusto é um achado de auditoria, não uma alteração no aplicativo: o teste direto usa crops do vídeo com degradações e compara com o ground truth. O E2E oficial é deliberadamente mais simples e continua aprovado. As diferenças devem ser investigadas antes de declarar robustez para produção.

## UNO

O mock usa somente `127.0.0.1`; nenhuma chamada saiu para overlays.uno. O comportamento observado confirma coalescência de valores no worker e espaçamento por limite informado pelo servidor. A resposta 500 produziu erro no worker. O caminho 429 e recuperação automática permanecem cobertos pelos testes unitários existentes, mas não foram executados como uma partida completa neste primeiro ciclo.

## Artefatos reutilizáveis

- `basketball_simulator.py`: vídeo e ground truth determinísticos.
- `run_functional_audit.py`: OCR Tesseract local e servidor mock UNO.
- `basketball_game/basketball_scoreboard.avi`: fonte de vídeo.
- `basketball_game/ground_truth.json`: valores esperados por frame.
- `functional/metrics.json`, `ocr_samples.json`, `uno_calls.json`: resultados brutos.
- `basketball_game/scoreboard_frame.png`: captura representativa do placar.
- `.github/workflows/functional-audit.yml`: execução manual e semanal no GitHub Actions.

## Bloqueios e limites

Não havia Xvfb instalado no container; a validação gráfica foi feita pelo caminho Qt headless suportado pelo projeto. Os modelos PP-OCR não estavam presentes, portanto testes PP-OCR foram classificados como bloqueados/ignorados pelo próprio conjunto de testes. Não foi feita nenhuma alteração em `src/` ou no funcionamento do aplicativo.
