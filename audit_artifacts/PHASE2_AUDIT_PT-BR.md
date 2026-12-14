# Fase 2 — auditoria funcional do ScoreSight-BAETATV

Execução retomada a partir do commit `762159e`, reaplicado sobre `feature/uno-smart-sync` (`6b459158`). Branch de trabalho: `audit/functional-phase2-uno-smart-sync`.

## Estado da base

A base contém as modificações BaetaTV/UNO, incluindo `uno_basketball_sync.py`, transporte UNO, dual-phone, integração de campos LED e os testes específicos. Nenhum arquivo funcional foi alterado nesta fase.

## Testes executados

| Grupo | Resultado |
|---|---:|
| Testes BaetaTV/UNO/phone/LED selecionados | **114 passed** |
| Suíte completa | **2221 passed, 50 skipped, 1 failed** |
| Repetição da falha TriCaster | **passed** |
| Modelo PP-OCR oficial | **bloqueado** |
| E2E simples da Fase 1 | aprovado anteriormente |

A falha completa foi `tests/test_outputs_api_options.py::test_tricaster_datalink_preset`, uma asserção de intervalo mínimo de 80 ms entre requisições. A repetição isolada passou, portanto o resultado é classificado como falha intermitente/flaky, não como aprovação. O conjunto permanece não totalmente aprovado.

## PP-OCR

Foi executado `scripts/fetch_models.py`, a rotina oficial, com verificação SHA-256. O download de `PaddlePaddle/PP-OCRv6_small_rec_onnx` falhou com `Tunnel connection failed: 403 Forbidden` no acesso à fonte oficial Hugging Face. Não há modelos locais nem arquivos parciais válidos. Todos os testes PP-OCR dependentes permanecem **bloqueados/não executados**; não foram classificados como aprovados.

## OCR sobre a mesma fixture

A fixture determinística contém quatro períodos, 320 interrupções/retomadas, 64 eventos de pontuação, resets de 14/24 s modelados, reflexos, desfoque, iluminação variável, baixa qualidade e perda de sinal.

No pipeline local Tesseract da Fase 1, foram observadas 195 leituras não vazias: 82 exatas e 113 incorretas, acurácia de 42,05%. Classificação heurística das 113 incorretas:

| Causa provável | Quantidade | Campo predominante |
|---|---:|---|
| Separador/formato de relógio | 65 | Time |
| Comprimento, perda ou outra divergência | 34 | Home/Away Score |
| Substituição de dígito | 14 | Home/Away Score |
| Confusão `1`/`\|` | 0 observada | — |

PP-OCR, motores adicionais e a comparação por condição não foram executados porque os modelos/fontes necessários não puderam ser obtidos. Isso é um bloqueio de ambiente, não um resultado negativo do motor.

## UNO e sincronização

O servidor mock foi usado exclusivamente em `127.0.0.1`. Nenhuma chamada foi enviada à API real. O worker demonstrou coalescência de comandos e espaçamento aproximado de 600 ms sob o limite simulado. Nas execuções do runner, foram observadas 4–6 chamadas efetivas, pois valores intermediários foram substituídos enquanto aguardavam envio. A resposta HTTP 500 foi observada no log do worker. Os testes unitários específicos validam resets reduzido/cheio, quatro períodos, correções, perda de clock, retomada, orçamento e score de 3 pontos.

## Desempenho medido

Na execução local do runner Tesseract + mock UNO: 5,178 s de parede, 2,525 s de CPU user e 0,616 s de CPU system. O mock UNO mediu intervalo médio de aproximadamente 600,4 ms e máximo de 602,3 ms entre chamadas observadas. P50/P95/P99 de latência por leitura, FPS sustentado do processo real e RAM por processo ainda estão **não executados**; não há base para inventar esses valores.

## Conclusão

O melhor resultado atualmente demonstrado é o Tesseract no cenário oficial simples, aprovado pelo E2E. Para placares físicos com degradações, a configuração não pode ser declarada ótima: a fixture robusta revelou 42,05% de acurácia e o PP-OCR não pôde ser comparado. A próxima execução necessária é repetir a matriz após liberar Hugging Face ou fornecer os artefatos oficiais por um canal permitido, mantendo a verificação SHA-256.
