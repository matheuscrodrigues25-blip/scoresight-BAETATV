# Fase 4 — validação contínua do aplicativo

Branch: `audit/functional-phase2-uno-smart-sync`, PR #2. A Fase 4 parte do commit `50abdc6` e não repete os benchmarks de crops da Fase 3.

## Aplicativo real

O workflow [49422640922](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/49422640922) baixou o PP-OCR Small oficial, iniciou o `src/main.py` real com Qt offscreen e executou o E2E PP-OCR. O E2E passou: HTTP pronto em 1,62 s, primeira leitura em 3,03 s, estado final em 11,01 s, encerramento em 0,41 s, OCR Small carregado sem fallback para Tesseract.

Esse E2E real usa o smoke fixture oficial de 510 frames. O ensaio de quatro períodos abaixo valida continuamente o sincronizador BaetaTV; portanto não é correto declarar que o aplicativo completo foi executado por 40 minutos de relógio de parede.

## Ensaio contínuo UNO

`phase4_continuous_audit.py` executou 2400 segundos simulados, quatro períodos de 600 s, com 148 interrupções, 144 amostras de perda de sinal, 48 recuperações, 24 resets de 14 s e 20 resets de 24 s. O endpoint UNO é apenas um mock local; nenhuma API real foi chamada.

| Métrica | Resultado |
|---|---:|
| Comandos efetivos do sincronizador | 276 |
| Comandos ingênuos no mesmo cenário | 4808 |
| Redução de chamadas | 94,26% |
| Drift do relógio mock | média/P50/P95/P99/máx = 0 s |
| Latência do sincronizador | média 0,0046 ms; P50 0,0041; P95 0,0064; P99 0,0174; máx 0,1530 |
| CPU user | 0,0234 s |
| CPU system | 0,0007 s |
| RAM máxima | 16.012 KB |

O mock registrou comandos de período, start/stop, resets e correções. A implementação experimental preserva o modo original porque é opt-in; não houve alteração do comportamento padrão do ScoreSight.

## Limitações honestas

Ainda não foi executado um vídeo de 40 minutos em tempo de parede com o aplicativo e o OCR a cada segundo: o runner atual lê arquivos de vídeo aceleradamente e o smoke E2E usa o fixture curto. Também não foi medida RAM/CPU do processo `src/main.py` durante uma partida completa, nem foi implementado nesta fase um mock HTTP GET/PATCH completo para o endpoint de controle UNO; os testes de planejamento e correção direta existentes continuam sendo unitários. Esses itens permanecem **não executados**, não aprovados.

## Evidências

- `audit_artifacts/phase4_continuous_audit.py`
- `audit_artifacts/phase4-local/continuous_metrics.json`
- `audit_artifacts/phase4-local/commands.json`
- `.github/workflows/phase4-audit.yml`
- Comentário automático do workflow no PR com stdout e JSON do E2E real.
