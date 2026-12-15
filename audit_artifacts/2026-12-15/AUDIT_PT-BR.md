# Auditoria funcional e de desempenho — 2026-12-15

## Escopo e segurança

Auditoria executada neste Windows, sem ScoreSight para a medição direta da
câmera, sem chamadas ao UNO de produção e sem alteração de serviços Tailscale.
Os arquivos JSON desta pasta são medições locais; o vídeo gravado existente foi
considerado apenas como referência, não como prova de hardware.

Hardware observado: Intel Core i7-14700HX (20 núcleos/28 threads), NVIDIA
GeForce RTX 4070 Laptop GPU (8 GB), driver 621.40.

## Resultado objetivo

| Teste | Resultado real | Interpretação |
|---|---:|---|
| OpenCV, índice 0, Any, 640×480/30 | 21,37 FPS em 5 s | fluxo abaixo do nominal; leitura bloqueia ~46,8 ms |
| OpenCV, índice 0, DirectShow | 21,38 FPS em 5 s | praticamente igual a Any |
| OpenCV, índice 0, Media Foundation | não abriu | backend indisponível para esse dispositivo/build |
| OpenCV, índice 1, Any/DirectShow | ~1 FPS em 4 s | dispositivo/estado não utilizável para a transmissão |
| OpenCV, índice 2, Any/DirectShow | 30,25 FPS em 4 s | fluxo nominal; identidade deve ser confirmada na UI |
| `grab()` no índice 0 | ~0,007 ms | não bloqueia; espera está em `retrieve()`/driver |
| `retrieve()` no índice 0 | ~46,5–47,3 ms | gargalo de entrega do frame, não CPU Python |
| CPU durante captura | ~3–7% total observado | CPU não saturada |
| ONNX Runtime providers | CPU + Azure; sem CUDA | PP-OCR não está acelerado pela RTX |
| Tailscale | Android ativo; iPhone offline | teste auxiliar físico possível só pelo Android ativo |

Os detalhes completos estão em `baseline_camera_index_0.json`,
`baseline_camera_index_0_grab_retrieve.json`, `baseline_camera_index_1.json` e
`baseline_camera_index_2.json`.

## Buffer e latência

`CAP_PROP_BUFFERSIZE` retornou `-1` no DirectShow, portanto o driver não expôs
controle de tamanho pelo OpenCV. O `grab()` rápido seguido de `retrieve()` que
espera aproximadamente um período de frame indica que a captura está sendo
ritmada pelo driver. Não foi possível provar, com segurança, a idade de cada
frame sem um marcador temporal visível no placar; não se deve declarar buffer
antigo como causa apenas pelo FPS.

O código atual do commit `4c6c0e3` já usa pacing nativo opt-in para câmera
OpenCV (`SCORESIGHT_NATIVE_CAMERA_PACING=1`), limita drivers não bloqueantes a
120 Hz e mantém uma única imagem pendente para OCR. Os testes unitários desse
contrato existem, mas ficaram condicionados à ausência do wheel Windows de
`tesserocr` no ambiente temporário.

## OCR/GPU

O pacote instalado foi `onnxruntime==1.32.0` (CPU). `get_available_providers()`
retornou `['AzureExecutionProvider', 'CPUExecutionProvider']`; não há
`CUDAExecutionProvider`. Logo, os números de PP-OCR observados anteriormente
(5,4/9,1 leituras/s) são CPU e não comprovam limitação da RTX. A aceleração é
tecnicamente possível com uma distribuição ONNX Runtime GPU compatível com
CUDA/cuDNN, mas exige uma instalação/validação separada e não deve ser feita no
ambiente de produção durante o jogo.

## Commit 4c6c0e3: comparação

A comparação estática mostra que o commit remove a espera artificial de 30 ms
para câmeras de hardware, preservando o pacing legado para arquivos, streams e
falhas. A medição direta acima foi feita fora do ScoreSight e, portanto, não é
uma medição “antes/depois” do pipeline completo. Não há base segura para mudar
mais código hoje: os resultados indicam seleção/estado do dispositivo como
causa provável, não um gargalo confirmado no OCR ou na GPU.

## Tailscale e UNO

O peer `realme-12-pro-5g` está ativo e direto; `iphone172` está offline. Nenhum
endpoint de câmera auxiliar foi inferido nem acessado. Latência de OCR →
validação → UNO não foi medida contra produção porque isso exigiria enviar
comandos, explicitamente proibido sem autorização. Os testes mock existentes
continuam sendo regressão de software, não comprovação de rede/UNO real.

## Portátil e regressão

Não foi gerado portátil validável: faltam os modelos PP-OCR, `dist/`, Python
3.13 exigido pelo projeto e o módulo nativo DirectShow compilado. Um artefato
parcial seria enganoso. A instalação temporária `.audit-venv` foi usada só para
OpenCV/ONNX/pytest e não faz parte do produto.

## Decisão para a transmissão

Nenhuma alteração funcional do produto foi aplicada. O commit de correção já
presente permanece intacto. Recomenda-se usar o dispositivo que reproduziu
30 FPS (índice 2 somente após confirmar visualmente que é a câmera correta),
manter o backend DirectShow/Any que abriu, e não habilitar CUDA experimental nem
fazer mudanças de Tailscale/UNO antes do jogo.
