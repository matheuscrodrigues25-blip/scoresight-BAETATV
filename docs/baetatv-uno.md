# BaetaTV — UNO Basketball Smart Sync

Integração opcional nativa com overlays de basquete do UNO. O modo UNO padrão e o OCR original continuam disponíveis.

## Configuração

1. Abra o ScoreSight e configure as áreas OCR de pontuação, faltas, período, cronômetro principal e cronômetro de ataque.
2. Selecione o modo UNO Basketball Smart Sync na aba UNO e configure o endpoint do seu overlay. Não compartilhe o token em logs, issues ou commits.
3. Comece com Dry run / Teste ativado. Confira os comandos no log usando o simulador ou uma partida gravada. Nenhuma requisição de atualização será enviada nesse modo.
4. Desative o teste somente em um overlay de ensaio. Verifique Q1–Q4, OT, pontuação, faltas, início/pausa e resets de 24/14 segundos.
5. Use Resync / Sincronizar para reconstruir a sincronização a partir das leituras atuais.
6. Mantenha aberto o painel de controle do UNO para o comportamento do cronômetro no zero.

## Proteções

- Duas leituras consecutivas para confirmar mudanças; mudanças suspeitas de pontuação exigem estabilidade adicional.
- Confirmação do período antes de comandos dependentes.
- Limite local móvel de 45 requisições por minuto e 10.000 por dia, respeitando também os limites retornados pelo UNO. Outros clientes podem consumir a mesma cota.
- Repetição controlada de requisições após falhas transitórias; comandos de início/reset vencidos são descartados.
- Se o OCR do relógio desaparecer por mais de três segundos, o sincronizador procura parar o relógio principal.

## Sincronização dos cronômetros

A detecção de movimento usa as leituras numéricas dos dois relógios, independentemente dos atrasos de validação do motor de jogo. O início é confirmado em duas leituras e a parada é inferida após aproximadamente 1,35 s sem mudança (0,35 s para leituras fracionárias, ou mais se a captura for lenta). O tempo parado antes do início do jogo não provoca uma parada imediata do ataque. Comandos de relógio têm prioridade sobre pontuação e faltas na fila, sem interromper requisições já em trânsito. Não são enviadas atualizações a cada segundo.

No log, `UNO basketball: StartGameClock confirmed; HTTP ... ms; queue + HTTP ... ms` permite distinguir o tempo de requisição do atraso de fila. O teste a seco não mede a latência real do UNO.

## Correção FIBA experimental

Desativada por padrão. Os comandos SetClockMinutes, SetClockSeconds e ResetGameClock ajustam o tempo, mas também a duração configurada do período. A correção é tentada somente com o cronômetro parado e leitura estável. O plano normaliza a duração para 10 minutos (períodos) ou 5 minutos (prorrogação) na próxima transição detectada. Uma interrupção no meio do plano pode deixar a duração modificada; nesse caso, restaure-a manualmente no UNO. Não use em transmissão antes de ensaiar.

Os tempos dos dois relógios são estimados a partir dos comandos confirmados e do ponto médio da requisição HTTP. Uma diferença estimada acima de 1,25 s pode ser corrigida durante uma pausa estável; quando só o ataque precisa de correção, não se reinicia o relógio principal. Uma nova leitura indicando retomada de jogo cancela as etapas ainda não enviadas. O procedimento usa os presets de 24/14 s e os tempos FIBA de 10/5 min. As estimativas não são leituras diretas do UNO. A API não oferece, nos comandos documentados e testados, um ajuste direto do relógio principal em movimento; portanto a precisão em tempo real depende da captura, da rede e das pausas.

## Validação

A revisão de precisão dos relógios inclui testes de contagem contínua, falsas paradas, prioridade, saltos de OCR, correção independente do ataque e recuperação de HTTP 503. Consulte os [workflows atuais](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions) para os resultados desta revisão. Os resultados e links de download abaixo pertencem à compilação anterior.

Testes focados: `python -m pytest tests/test_uno_basketball_sync.py tests/test_uno_basketball_transport.py -q`.

A [CI completa](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945616557) do commit `026dbd9` foi aprovada nos quatro ambientes: Windows (2.225), Ubuntu/Python 3.13 (2.220), Ubuntu/Python 3.14 (2.220) e macOS (2.219), totalizando 8.884 aprovações e nenhuma falha inesperada. No macOS houve dois testes com falha esperada. Lint e formatação também foram aprovados.

O [build Windows e Linux](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689) foi aprovado; a compilação macOS foi cancelada. Para ensaios, baixe a [versão portátil Windows](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689/artifacts/16116588371), disponível até 14/12/2026. O teste com o OBS e o endpoint UNO real permanece pendente. Não há garantia de sincronização exata em produção.

O desenvolvimento está no [PR #1](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/pull/1), sem merge na `main`. Consulte o [README](../README.md) para os downloads, recursos e avisos sobre atualizações.
