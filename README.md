<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png"/>
  <img src="docs/logo.png" alt="ScoreSight" width="420"/>
</picture>

# ScoreSight — BaetaTV

**Reconhecimento de placares esportivos por OCR em tempo real. Gratuito, de código aberto e desenvolvido para transmissões ao vivo.**

Edição adaptada pela BaetaTV a partir do [ScoreSight original](https://github.com/royshil/scoresight), com integração inteligente de basquete ao overlays.uno, diretamente no programa.

[![Testes CI](https://img.shields.io/github/actions/workflow/status/matheuscrodrigues25-blip/scoresight-BAETATV/ci.yml?branch=feature%2Funo-smart-sync&label=Testes%20CI)](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/workflows/ci.yml)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue)](LICENSE)

[**Download de teste para Windows**](#download-e-instalação) ·
[**Manual do UNO Basquete**](docs/baetatv-uno.md) ·
[**Alterações da BaetaTV**](CHANGELOG.md) ·
[**Documentação original**](https://royshil.github.io/scoresight/) ·
[**Reportar problema**](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/issues)

</div>

## Sobre o projeto

O ScoreSight transforma imagens de placares físicos ou digitais em dados utilizáveis na produção esportiva. Basta selecionar uma fonte de vídeo, delimitar os campos que devem ser lidos e configurar os destinos dos dados.

A edição BaetaTV mantém o motor OCR, as fontes de captura, os recursos de calibração e as integrações existentes. Seu diferencial é o modo **UNO Basketball Smart Sync**, desenvolvido para automatizar placares de basquete sem depender de um aplicativo intermediário.

## Integração inteligente com UNO — Basquete

- Pontuação das duas equipes, faltas, períodos e prorrogações.
- Início e pausa do cronômetro principal; controle independente do relógio de ataque.
- Detecção de reinícios para 24 e 14 segundos, distinguindo-os da contagem normal.
- Validação de leituras e proteção contra alterações suspeitas do OCR.
- Fila assíncrona, confirmação de período, recuperação de falhas transitórias e descarte de comandos de relógio vencidos.
- Controle local de até 45 requisições por minuto e 10.000 por dia, também respeitando os limites retornados pela API.
- Modo de teste sem envio à API e botão de resincronização.
- Correção experimental do tempo principal parado, desativada por padrão, para períodos FIBA de 10 minutos e prorrogações de 5 minutos.

**Atenção:** a correção experimental altera temporariamente a duração configurada no UNO. A sincronização usa uma estimativa local, não a leitura direta do relógio do overlay. Faça um ensaio antes de usar em transmissão oficial. O modo UNO original permanece disponível.

Consulte o [manual completo em português](docs/baetatv-uno.md).

## Recursos do ScoreSight

- Captura de câmeras USB, placas de captura, NDI®, streams RTSP/HTTP, tela ou janela (Windows/macOS) e arquivos de vídeo.
- Correção de perspectiva por quatro pontos, recorte, rotação e estabilização da imagem.
- Campos OCR personalizáveis para números, texto, relógios e contagem de luzes indicadoras.
- Ajustes de confiança, formatos, expressões regulares, binarização e filtros por campo.
- Modelos PP-OCRv6 e Tesseract, com ferramentas de coleta e anotação de dados.
- Acompanhamento de partidas de basquete, futebol, futsal, handebol, hóquei no gelo, futebol americano e vôlei.
- Até 15 leituras por segundo por campo, conforme a capacidade do computador.
- Perfis e múltiplas instâncias, interface clara/escura e 14 idiomas, incluindo português do Brasil.

## Integrações

| Destino | Funcionamento |
|---|---|
| OBS Studio | Atualização de fontes de texto via OBS WebSocket v5 |
| overlays.uno | API de controle, Essentials e modo inteligente de basquete |
| vMix | Atualização HTTP/TCP de títulos |
| Navegador | Placar, relógio e outros overlays transparentes |
| Servidor HTTP local | HTML, JSON, XML e CSV; porta padrão 18099 |
| Arquivos de texto | Arquivos por campo, CSV e XML |
| Team Performance | Endpoints de placar e relógio de ataque |
| Aplicações próprias | HTTP POST/PUT/GET, TCP, UDP e WebSocket |

Outras integrações e detalhes estão na [documentação original](https://royshil.github.io/scoresight/integrations.html).

## Download e instalação

A compilação de teste BaetaTV é baseada no ScoreSight **0.5.0**, commit [026dbd9](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/commit/026dbd96ef9beede087d7c92959d045e5b2fa3b1), na branch `feature/uno-smart-sync`.

| Windows 64 bits | Arquivo de teste |
|---|---|
| Portátil (recomendado) | [Baixar ZIP portátil](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689/artifacts/16116588371) |
| Instalador | [Baixar instalador](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689/artifacts/16117002125) |

Os artefatos acima expiram em **14/12/2026** e podem exigir login no GitHub. Consulte as [compilações da BaetaTV](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/workflows/build.yml) para novas versões. Ainda não há uma release estável da edição BaetaTV.

Para utilizar a versão portátil, extraia o arquivo ZIP (inclusive o ZIP interno, se houver) e abra `scoresight.exe`. Faça uma cópia das configurações antes de experimentar. O programa pode compartilhar configurações com outras instalações; use um perfil separado quando necessário.

A versão original possui [releases próprias](https://github.com/royshil/scoresight/releases/latest). Não confunda essas versões com a edição BaetaTV: uma atualização pelo canal original pode substituir as alterações desta edição. Até que exista um canal de atualização próprio, prefira atualizar manualmente pelo GitHub da BaetaTV.

## Guia rápido

1. Abra uma câmera, captura, janela, stream ou arquivo de vídeo.
2. Ajuste o enquadramento do placar, se necessário.
3. Configure os campos de pontuação, relógio, período, faltas e relógio de ataque.
4. Confira as leituras do OCR e ajuste os filtros até obter resultados estáveis.
5. Para basquete, escolha a modalidade Basquetebol e abra a saída UNO.
6. Ative **UNO Basketball Smart Sync** e informe a URL da API do overlay.
7. Comece com **Dry run / Teste** ativado; confira os comandos no log.
8. Desative o modo de teste somente em um overlay de ensaio e inicie o envio.

Não compartilhe a URL da API: o token permite controlar seu overlay.

A saída local pode ser consultada em [http://localhost:18099/json?pivot](http://localhost:18099/json?pivot), e o estado de jogo em `/game`.

## Validação técnica

Resultados da [CI oficial do fork](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945616557), referentes ao commit 026dbd9:

| Ambiente | Testes aprovados | Ignorados | Falhas esperadas |
|---|---:|---:|---:|
| Windows — Python 3.13 | 2.225 | 10 | 0 |
| Ubuntu — Python 3.13 | 2.220 | 15 | 0 |
| Ubuntu — Python 3.14 | 2.220 | 15 | 0 |
| macOS — Python 3.13 | 2.219 | 14 | 2 |

Total: 8.884 aprovações em quatro ambientes, sem falhas inesperadas. Lint e formatação aprovados. A [compilação](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/actions/runs/47945420689) para Windows x64 e Linux x64 foi aprovada; o build macOS ARM64 foi cancelado.

**Pendente:** ensaio com OBS, captura real e a API do UNO, especialmente a correção experimental do tempo. A aprovação automatizada não é garantia de sincronização perfeita em uma transmissão.

## Desenvolvimento

A edição é mantida em uma branch separada. Para baixar o código da integração:

```bash
git clone --branch feature/uno-smart-sync https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV.git
cd scoresight-BAETATV
```

O programa usa Python 3.13, PySide6, OpenCV, ONNX Runtime e Tesseract. Siga o [guia original de compilação](https://royshil.github.io/scoresight/development/building.html) para instalar dependências, gerar a interface, baixar modelos OCR e compilar por plataforma.

Testes focados da integração:

```bash
python -m pytest tests/test_uno_basketball_sync.py tests/test_uno_basketball_transport.py tests/test_outputs_uno.py -q
```

Acompanhe o [pull request da integração](https://github.com/matheuscrodrigues25-blip/scoresight-BAETATV/pull/1). Para contribuir, consulte [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) e [SECURITY.md](SECURITY.md).

## Documentação e tutoriais do projeto original

[Instalação](https://royshil.github.io/scoresight/INSTALL.html) · [Primeiros passos](https://royshil.github.io/scoresight/quickstart.html) · [Fontes de vídeo](https://royshil.github.io/scoresight/sources.html) · [Campos OCR](https://royshil.github.io/scoresight/boxes.html) · [Ajustes de reconhecimento](https://royshil.github.io/scoresight/recognition-tuning.html) · [OBS](https://royshil.github.io/scoresight/obs.html) · [UNO](https://royshil.github.io/scoresight/uno.html) · [API HTTP](https://royshil.github.io/scoresight/http_server.html) · [Solução de problemas](https://royshil.github.io/scoresight/troubleshooting.html)

<a href="https://youtu.be/21LhNHbH9gU"><img src="docs/videos/01-overview.jpg" width="40%" alt="Apresentação do ScoreSight original"/></a>
<a href="https://youtu.be/vMrr92-3LeI"><img src="docs/videos/12-uno.jpg" width="40%" alt="Tutorial original da integração UNO"/></a>

## Créditos e licença

- **Projeto original:** [ScoreSight](https://github.com/royshil/scoresight), Roy Shilkrot / OCC AI e colaboradores.
- **Adaptação BaetaTV:** integração inteligente de basquete com UNO neste fork, voltada à produção esportiva.
- **Licença:** [MIT](LICENSE). Os avisos de direitos autorais originais são preservados.

O projeto utiliza bibliotecas de código aberto com suas respectivas licenças, incluindo PySide6, OpenCV, PaddleOCR, ONNX Runtime, Tesseract, tesserocr, cyndilib, FastAPI e obsws-python.

NDI® e os nomes de outros produtos pertencem a seus respectivos titulares. Esta edição não é afiliada nem endossada por OBS Studio, vMix, overlays.uno ou outras plataformas mencionadas.

Para apoiar o desenvolvimento original, consulte [GitHub Sponsors](https://github.com/sponsors/royshil) e [Patreon](https://www.patreon.com/RoyShilkrot).
