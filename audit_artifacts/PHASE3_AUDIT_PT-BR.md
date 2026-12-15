# Fase 3 — comparação OCR e telemetria

Execução: GitHub Actions `OCR eval`, run [49420128993](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/49420128993), na branch `audit/functional-phase2-uno-smart-sync`. Esta fase não repetiu a auditoria funcional da Fase 2.

## PP-OCR versus Tesseract

Os modelos PP-OCR oficiais foram baixados, verificados e executados pelo GitHub Actions. Tiny e Small usaram exatamente os mesmos crops e datasets.

| Dataset | Motor | Exact | Dígitos | CER | Vazio | Latência single p50/p95 (ms) |
|---|---|---:|---:|---:|---:|---:|
| TextOCR (1276) | Tesseract tuned | 52,2% | — | — | — | — |
| TextOCR (1276) | PP-OCR Tiny | 90,8% | 91,8% | 5,8% | 2,0% | 3,1 / 4,1 |
| TextOCR (1276) | PP-OCR Small | **94,7%** | 95,7% | 3,0% | 0,1% | 15,9 / 16,4 |
| Commons (1044) | Tesseract tuned | 58,0% | — | — | — | — |
| Commons (1044) | PP-OCR Tiny | 88,1% | 89,3% | 7,1% | 1,9% | 3,2 / 3,3 |
| Commons (1044) | PP-OCR Small | **94,8%** | 95,1% | 2,5% | 0,5% | 15,6 / 16,4 |
| Synthetic 7-seg (56) | PP-OCR Tiny | 100,0% | 100,0% | 0,0% | 0,0% | 3,2 / 3,3 |
| Synthetic 7-seg (56) | PP-OCR Small | 100,0% | 100,0% | 0,0% | 0,0% | 15,5 / 16,1 |

O pipeline PP-OCR da aplicação reproduziu os mesmos resultados: `accurate` equivaleu ao Small e `fast` ao Tiny. Isso foi verificado nos três datasets.

## Precisão por campo

No dataset Commons, que contém campos de placar físico:

| Campo | Small | Tiny |
|---|---:|---:|
| clock | **94,2%** | 79,5% |
| number | **96,1%** | 91,9% |
| period | **97,4%** | 91,0% |
| score | **94,8%** | 91,9% |
| text | **90,3%** | 77,6% |

Em tecnologia `led7`, Small marcou 95,4% e Tiny 90,3%. Em baixa qualidade `bulb`, a diferença aumentou: 85,2% contra 64,8%.

## Pré-processamento e cronômetros

O OCR Eval comparou variantes Tesseract com e sem binarização e variantes tuned; nenhuma alteração de baseline foi introduzida nesta fase. O PP-OCR usa as configurações oficiais do pipeline e apresentou ganho substancial nos relógios físicos.

Os testes determinísticos da sincronização UNO cobrem start/stop, resets reduzido e cheio, correção, perda de leitura, recuperação, quatro períodos e pontuação de três pontos. A execução de uma partida completa temporizada pelo pipeline real, com FPS/CPU/RAM do processo e P50/P95/P99 de cada transição UNO, permanece **não executada** neste workflow: o OCR Eval é um benchmark de crops, não um ensaio temporal do aplicativo.

## Conclusão

Para placares físicos de basquete, a melhor configuração medida é **PP-OCR Small/accurate**, especialmente para `clock` (94,2%) e `score` (94,8%). Tiny/fast é aproximadamente 5× mais rápido por crop, mas perde 8,7 pontos no clock e 2,9 pontos no score no Commons. Tesseract tuned permanece significativamente abaixo dos dois motores PP-OCR nos datasets comparáveis.

Não foram inventadas métricas de FPS, RAM, CPU ou P95/P99 do pipeline contínuo. Esses itens estão marcados como não executados e requerem um workflow de benchmark do processo real separado do OCR Eval.
