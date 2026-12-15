# Continuação da auditoria — commit 7b85747

## Dispositivos OpenCV identificados

A enumeração exibida pelo portátil e o valor persistido (`value`) confirmam a
ordem real usada pelo OpenCV/DirectShow nesta máquina:

| Índice | Nome | Evidência |
|---:|---|---|
| 0 | Iriun Webcam | lista do portátil + DirectShow |
| 1 | ACER HD User Facing | `scoresight.json`: `value: "1"`; lista do portátil |
| 2 | OBS Virtual Camera | lista do portátil + DirectShow |

## Comparação do portátil 4c6c0e3

Perfis descartáveis, mesma câmera Acer, mesmo JSON de configuração, DirectShow,
YUY2, 640×480, 30 FPS configurado, OCR em 1/s, sem `SCORESIGHT_DUAL_PHONE`:

| Pacing nativo | FPS mostrado pelo portátil | Observação |
|---|---:|---|
| desligado | 15,3 | estável durante a observação |
| ativado | 15,3–15,4 | sem ganho mensurável |

O teste OpenCV livre, sem ScoreSight segurando a câmera, deu 15,0 FPS em 6 s
(90 frames), intervalo mediano 64,5 ms, `read()` médio 67,1 ms e
`retrieve()` médio 66,0 ms. Any e DirectShow foram iguais; Media Foundation não
abriu. O `grab()` ficou em ~0,007 ms. Portanto, o gargalo comprovado está na
entrega bloqueante do driver, antes do `sleep_fps_target`; o commit 4c6c0e3 não
tem efeito nesse caso. Os resultados estão em `acer_index1_free.json` e nos
ensaios FOURCC `acer_index1_YUY2.json`/`acer_index1_MJPG.json`.

Solicitar MJPG não alterou o modo: o driver continuou reportando YUY2 e 15 FPS.
Não há correção segura de software comprovada neste teste.

## Idade dos fotogramas e buffer

`CAP_PROP_BUFFERSIZE` e `CAP_PROP_POS_MSEC` retornaram -1. O driver não expõe
tamanho nem timestamp de buffer através do OpenCV. Como `grab()` é imediato e
`retrieve()` espera um período de ~66 ms, não há evidência de uma fila Python
acumulando frames. A idade exata do frame não pode ser calculada sem um marcador
temporal no conteúdo da câmera; declarar 1–2 s de buffer seria especulação.

No modo dual-phone, o código impõe `PHONE_MAX_AGE = 0.8 s` e descarta imagem do
telefone mais antiga. A observação anterior encontrou o peer Android enviando,
mas os perfis desta comparação desligaram o modo dual-phone e não alteraram o
Tailscale.

## GPU PP-OCR

Em `.audit-venv`, `onnxruntime-gpu==1.32.0` retornou `GPU` e listou
`CUDAExecutionProvider`, mas a criação de sessão reportou erro de DLL ausente
(`cublasLt64_13.dll`; requisito cuDNN 9/CUDA 13) e a sessão efetiva caiu para
`CPUExecutionProvider`. `nvidia-smi` não mostrou processo de cálculo nem uso da
GPU. O portátil de backup continua intacto e usa ONNX Runtime CPU.

Conclusão: a RTX é compatível em princípio, mas não está pronta para PP-OCR
neste ambiente isolado. Não instalei CUDA/cuDNN no sistema nem alterei a versão
de produção.

## Cronômetros e origem provável do atraso

Não houve envio ao UNO de produção. A medição real da etapa de rede, portanto,
permanece deliberadamente não executada. A análise do código e os testes locais
mostram estes atrasos determinísticos possíveis:

- captura Acer: ~66 ms por frame;
- OCR configurado: ~0,9–1,0 leitura/s;
- primeira confirmação de movimento do cronômetro: exige uma segunda leitura;
- validação de placar: `SCORE_SETTLE = 0,8 s` para mudanças pequenas;
- leitura considerada velha pelo UNO: `capture_at` acima de 1,0 s é descartada;
- modo dual-phone: frame auxiliar acima de 0,8 s é descartado;
- correção de relógio parado: só após 1,8 s de parada e com cooldown de 8 s.

Assim, o atraso de 1–2 s é compatível principalmente com a cadência de OCR de
1/s somada à confirmação/validação, e não com uma fila de frames comprovada.
Para separar definitivamente OCR, validação e HTTP seria necessário um perfil
de teste com placar marcado e endpoint UNO mock; a produção não foi tocada.

## Regressão

- `tests/test_uno_basketball_sync.py`: **27 passed**.
- `tests/test_uno_basketball_transport.py`: **23 passed, 1 failed**;
  falha em `test_direct_clock_aborts_on_new_transition_during_get`, que não
  levantou `SendSkipped` durante a transição simulada. Não corrigi isso nesta
  etapa porque é uma regressão de transporte e qualquer ajuste exige nova
  rodada de testes mock antes de considerar publicação.

## Decisão

Nenhuma alteração de produto foi aplicada. A recomendação operacional para hoje
é usar a Acer isolada, confirmar o status de 15 FPS e evitar habilitar CUDA,
dual-phone ou mudanças de backend sem validação adicional. O portátil de backup,
o UNO de produção e os serviços Tailscale não foram modificados.
