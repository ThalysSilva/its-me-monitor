# It’s Me — Monitor de Conexão

O It’s Me acompanha o ping no Windows e no Linux em uma faixa flutuante no canto da tela. Deixe a faixa aberta durante uma chamada ou partida para conferir se uma travada coincidiu com um pico de latência ou pings sem resposta.

![Faixa flutuante do It’s Me em um exemplo de conexão oscilando, com ping de 112 ms e 3 de 60 pings sem resposta](docs/imagens/sobreposicao.png)

*Faixa com os detalhes abertos e dados de exemplo.*

## Como usar

1. Abra o It’s Me para começar a medir.
2. Pressione **Ctrl + Alt + G** ou clique em **Mostrar sobreposição** para acompanhar o ping enquanto usa outro app.
3. Clique em **Detalhes** para ver o resumo do último minuto.

Você pode arrastar a faixa, ajustar sua opacidade, trocar o atalho e ativar a inicialização com o sistema. A medição pausa quando a faixa está escondida e a janela principal fica fora de foco.

O ping mede o trajeto até `www.google.com`. Os indicadores descrevem o desempenho desse trajeto.

## Como executar

Se você recebeu um pacote portátil, extraia a pasta inteira e abra `Monitor-de-Conexao.exe` no Windows ou `Monitor-de-Conexao` no Linux.

Para rodar a partir do repositório, use Python 3.10 ou superior em uma sessão gráfica. Execute os comandos na raiz do projeto com seu ambiente virtual ativo.

```sh
python -m pip install .
python -m monitor_conexao
```

## Desenvolvimento

O It’s Me usa Python e PySide6.

- Regras de medição, configurações avançadas e compatibilidade. [Especificação do projeto](docs/especificacao.md)
- Ambiente de desenvolvimento e geração dos pacotes. [Executar e distribuir](docs/especificacao.md#executar-e-distribuir)
