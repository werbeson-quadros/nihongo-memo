# Nihongo MEMO 日本語

Lista de estudo de japonês que roda no seu PC e fica acessível para qualquer aparelho da rede local (celular, tablet, outro PC).

Cada item tem: **tópico** (kanji, palavra, gramática…), **leitura** (romaji para kana, hiragana para kanji), **significado**, **estrutura**, **quando usar**, **categoria gramatical**, **nível JLPT** e **leituras do kanji** (on/kun).

## Recursos
- Arrastar itens para cima/baixo e colunas para os lados (mouse ou toque)
- **Esconder respostas**: mostra só os tópicos; clique numa célula para revelar
- Cor na borda lateral de cada item (22 cores) e botão para ligar/desligar todas
- 20 fontes japonesas para a coluna de tópicos, com ajuste de tamanho
- Busca, romaji automático para palavras em kana
- Dados salvos em `dados.json`, com cópia diária em `backups/`

## Como rodar (Windows)
1. Instale o [Python 3](https://www.python.org/downloads/) marcando "Add python.exe to PATH".
2. Dê dois cliques em `iniciar.bat`. Na primeira vez ele baixa as fontes para `web/fonts/`.
3. Abra o endereço mostrado (`http://localhost:8765` ou `http://<ip-do-pc>:8765` no celular).
   Se o Firewall perguntar, permita em "Redes privadas".

Em Linux/macOS: `python3 baixar_fontes.py && python3 servidor.py`

As fontes são do Google Fonts (licença SIL Open Font License).
