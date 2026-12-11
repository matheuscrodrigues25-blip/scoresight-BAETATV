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

## Sincronização direta dos relógios UNO (opcional)

O overlay Basketball testado pela BaetaTV expõe `GET /control` e `PATCH /control` na mesma base do endpoint `/api`. O payload de Content contém MatchTime e ShotTime (timecontrol), cujo value representa tempo decorrido em milissegundos. O alvo de reset fica em MatchTimeMinutes/Seconds e ShotTimeSeconds. A correção envia exclusivamente MatchTime e/ou ShotTime, sem alterar alvos, duração de quartos, prorrogações, presets, pontuação ou design.

Ative a opção **Sincronização direta dos relógios UNO** somente em um overlay de ensaio. A cada cinco segundos de OCR válido, a integração consulta os dois relógios em uma requisição, calcula o tempo restante usando UTC/isRunning/value, e corrige diferenças de pelo menos 2 s no principal ou 1,5 s no ataque, em uma única requisição PATCH. A leitura e a escrita contam conservadoramente no orçamento local; ficam reservadas oito chamadas por minuto e cem por dia para comandos essenciais. O modo a seco não envia GET nem PATCH. O modo direto não executa o antigo procedimento experimental que alterava a duração dos períodos.

Os comandos originais continuam responsáveis por início/parada e resets. Uma correção direta não força mudança de estado de execução quando o UNO e o OCR discordam. São descartadas leituras antigas, candidatas não confirmadas, transições pendentes, períodos divergentes, respostas inválidas e correções sem orçamento. Sincronize o relógio do Windows automaticamente e mantenha o painel UNO aberto. A latência da câmera, a resolução do visor físico e a rede ainda limitam a precisão. A operação real precisa ser homologada com a mesma configuração da transmissão, inclusive a coexistência com o painel UNO e o reset para 10:00/24/14.

O operador confirmou em ensaio manual que o PATCH conjunto preservou 10 minutos de quarto, 5 de prorrogação e presets de 24/14 s, e ambos os relógios continuaram diminuindo. A integração automatizada é uma nova alteração e requer seu próprio ensaio.

## Validação

A revisão de precisão dos relógios inclui testes de contagem contínua, falsas paradas, prioridade, saltos de OCR, correção independente do ataque e recuperação de HTTP 503. Consulte os [workflows atuais](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions) para os resultados desta revisão. Os resultados e links de download abaixo pertencem à compilação anterior.

Testes focados: `python -m pytest tests/test_uno_basketball_sync.py tests/test_uno_basketball_transport.py -q`.

A [CI completa](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945616557) do commit `026dbd9` foi aprovada nos quatro ambientes: Windows (2.225), Ubuntu/Python 3.13 (2.220), Ubuntu/Python 3.14 (2.220) e macOS (2.219), totalizando 8.884 aprovações e nenhuma falha inesperada. No macOS houve dois testes com falha esperada. Lint e formatação também foram aprovados.

O [build Windows e Linux](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689) foi aprovado; a compilação macOS foi cancelada. Para ensaios, baixe a [versão portátil Windows](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689/artifacts/16116588371), disponível até 14/12/2026. O teste com o OBS e o endpoint UNO real permanece pendente. Não há garantia de sincronização exata em produção.

O desenvolvimento está no [PR #1](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/pull/1), sem merge na `main`. Consulte o [README](../README.md) para os downloads, recursos e avisos sobre atualizações.

## Revisão de campo — final de dezembro de 2026

O desenho do overlay UNO, o modo tradicional e o controle manual permanecem
inalterados. A sincronização direta é opcional e desligada por padrão. A correção FIBA que alterava temporariamente a duração não está exposta na interface atual.

### Relógios e pontuação

- A integração inteligente recebe o valor que já passou pelos filtros de
  formato e confiança antes da média das últimas cinco leituras. A suavização
  continua funcionando nos outros outputs. Leituras capturadas há mais de um
  segundo não são usadas para acionar os relógios; o watchdog existente protege
  contra perda prolongada da fonte.
- O início precisa de duas observações coerentes, e um zero isolado não encerra
  um relógio em movimento. A pontuação de +1/+2 aguarda 800 ms de estabilidade;
  um +3 confirmado não precisa esperar essa janela. Cada equipe tem sua própria
  janela. Uma animação mais lenta que a janela ainda pode gerar dois eventos.
- Configure Time como `Time`, Shot Clock como `Number` ou `Time`, e os demais
  campos numéricos como `Number`. Use os formatos corretos. Desligue
  **Smooth over last 5 readings** e **Skip OCR while image is unchanged** nos
  dois relógios durante a calibração. Comece em PP-OCR Accurate a 5 detecções/s;
  aumente apenas se a taxa efetiva e a confiança permanecerem boas. Para décimos,
  experimente 10–15 detecções/s. Não force Fast sem ensaio com o placar real.

### Dígito 1 em placares LED (opcional)

Se o PP-OCR não reconhecer um 1 desenhado como barra vertical, há um decodificador
opcional que agrega a classe `|` (incluindo a forma de largura cheia) à classe
`1` somente em caixas Number/Time. A filtragem de formato/confiança permanece.
Ele está desligado por padrão, pois uma borda vertical também pode ser confundida
com o dígito. Para um ensaio isolado, inicie a versão portátil pelo PowerShell:

```powershell
$env:SCORESIGHT_PPOCR_LED_ONE = "1"
.\scoresight.exe
```

Fechar o terminal ou remover a variável e reiniciar restaura o reconhecimento
original. Compare com gravações do mesmo placar, incluindo todos os dígitos.

### Câmera de celular pela rede privada Tailscale (opcional)

O servidor HTTPS da câmera já existe. Para usar HTTPS confiável no celular,
configure **Tailscale Serve**, nunca Funnel. Verifique se o notebook e o celular
pertencem à sua tailnet e se a câmera do ScoreSight utiliza a porta 18100
(ou substitua pela porta mostrada na tela). Num terminal do notebook:

```powershell
tailscale serve --https=8443 https+insecure://127.0.0.1:18100
```

Mantenha esse terminal aberto durante o teste. Copie o endereço HTTPS privado
mostrado pelo Tailscale. Em outro PowerShell, na pasta da versão portátil:

```powershell
$env:SCORESIGHT_PHONE_TAILSCALE_URL = "https://SEU-NOTEBOOK.SUA-TAILNET.ts.net:8443"
.\scoresight.exe
```

Escolha Phone camera e leia o QR code. O ScoreSight não cria túneis nem altera
configurações do Tailscale; a variável só altera o endereço divulgado no QR,
mantendo a chave de acesso existente. O endereço precisa ser a origem HTTPS
`.ts.net` (sem caminho ou query). O proxy ignora o certificado autoassinado
somente no salto local para o servidor existente. A conexão do celular utiliza
o certificado HTTPS do Serve e continua restrita às permissões da tailnet.
Não compartilhe a chave do QR ou o endereço completo com pessoas não autorizadas.
O modo LAN original continua disponível sem a variável. Se a porta 18100 estiver
ocupada, ajuste o proxy para a porta HTTPS real exibida pelo ScoreSight.

### Pacote de homologação integrado: duas fontes e OCR híbrido

Use o lançador [baetatv_field_test.ps1](../scripts/baetatv_field_test.ps1) na pasta do executável portátil, fechando a instância anterior:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\baetatv_field_test.ps1
```

O perfil `baetatv-final-teste` guarda configurações e caixas OCR separadas da configuração padrão. Configure a modalidade basquete e apenas o endpoint de uma cópia do overlay. O lançador ativa a câmera auxiliar, o decodificador LED 1 e o híbrido Fast/Accurate. Não ativa a saída UNO, nem a sincronização direta automaticamente. As opções -SingleSource, -NoHybrid e -NoLedOne permitem isolar falhas. Para Tailscale privado, use -TailscaleOrigin com a origem HTTPS real .ts.net, configurada conforme a seção anterior. Não habilite Funnel.

Selecione a fonte principal habitual (placar geral). O modo duas fontes coloca a imagem principal no painel esquerdo e a câmera do celular no painel direito, preservando a proporção num canvas fixo 2560x720. Na aba UNO, habilite Basketball Smart Sync e use **Link da câmera auxiliar** para copiar localmente a URL privada e verificar a porta HTTPS real. Enquadre o relógio de ataque no celular, abra o link e conceda a permissão de câmera. Mantenha o navegador aberto. Configure as caixas OCR na nova imagem composta; não reutilize coordenadas de uma fonte única. Evite rotação/correção geométrica global do canvas, e aproxime fisicamente cada câmera para manter os dígitos grandes.

O quadro auxiliar é obtido sem bloquear a captura principal. Se o último JPEG recebido tiver mais de 800 ms, o painel direito fica preto até a recuperação. O limite mede a idade desde a recepção no servidor, não o atraso total da câmera/rede. O tamanho dos painéis limita a resolução a 1280x720 por fonte. Este modo admite uma fonte principal mais um celular, não duas fontes arbitrárias independentes. A composição por OBS continua disponível como alternativa (-SingleSource).

No modo híbrido, escolha PP-OCR Fast ou Automatic (quando usando Fast). Números lidos com confiança inferior a 90% são retidos; se houver pelo menos 60 ms de orçamento estimado, uma caixa por ciclo é relida pelo Accurate, com rodízio entre caixas duvidosas. Só é publicada a releitura com confiança de pelo menos 90%, ainda sujeita aos filtros normais. Não há garantia de que a inferência termine em 60 ms. Comece com 5 detecções/s, compare com Accurate e ajuste o desempenho medido. A opção é experimental e pode aumentar leituras vazias.

### Roteiro único de homologação

| Caso | Verificação esperada |
|---|---|
| Inicialização | Perfil de ensaio, duas imagens, caixas calibradas, saída UNO desligada |
| Rede privada | Celular conecta na tailnet; QR/link privado; perda e retorno de conexão |
| OCR | Dígitos 0–9, 41, 11, relógios com segundos e décimos, sem confundir nomes |
| Híbrido | Comparar Fast, Accurate e híbrido na mesma gravação; medir confiança e taxa |
| Teste a seco | Cestas +1/+2/+3, faltas, períodos, início, pausa, 24/14 e zero sem API |
| Sincronização direta | Ativar em cópia UNO; provocar discrepâncias nos dois relógios, verificar contagem e reset para 10:00, 24 e 14 |
| Interrupções | Paradas rápidas, fonte auxiliar escura/desligada, perda de fonte principal e de internet, retomada |
| Carga | Simular quatro quartos de 10 minutos com muitas paradas, verificar cabeçalhos de cota e volume de dados, latência e logs |
| OBS | Conferir visualmente o overlay original, painel de controle e saída gravada |
| Contingência | Desativar sincronização direta, retornar ao modo tradicional ou ao executável anterior |

### Critério de liberação

Os testes automatizados e a compilação validam comportamento do programa, não
a latência do sistema real. Compare uma gravação do placar físico com a saída
UNO durante início, pausa, resets 24/14, zero, cesta animada e perda de sinal.
Não há garantia de 500 ms em mostradores de segundos inteiros: a primeira
mudança visual pode acontecer até um segundo depois do início físico, além da
latência da câmera, OCR e rede. Preserve o executável anterior e o painel manual
como contingência. Não habilite os recursos opcionais na final sem ensaio.
