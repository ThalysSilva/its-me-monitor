# Especificação do It’s Me

Aplicativo de desktop para Windows e Linux, em Python com PySide6. Traz para uma interface gráfica o acompanhamento contínuo de `ping www.google.com -t` no Windows, com comportamento equivalente no Linux.

A ideia é conferir se a conexão até o destino de teste está oscilando na hora em que uma videochamada ou um jogo trava. O ping mede o tempo de ida e volta e identifica tentativas sem resposta. O resultado dá uma pista sobre o trajeto até `www.google.com`. A causa de um problema na chamada ou no jogo pode continuar em aberto.

## Executar e distribuir

Para executar a partir do código em uma sessão gráfica, use Python 3.10 ou superior, de preferência em um ambiente virtual.

```sh
python -m pip install .
python -m monitor_conexao
```

Para desenvolver no VS Code, crie um ambiente virtual `.venv` e instale o projeto com `python -m pip install -e ".[dev]"` dentro dele. Se o VS Code já estiver usando outro Python, selecione o da pasta `.venv` em **Python: Selecionar Interpretador**. Rode `ruff check .` e `pyright` no ambiente para conferir os diagnósticos do projeto.

Para distribuir o aplicativo sem exigir Python na máquina de destino, gere o pacote no próprio sistema de destino.

```sh
python -m pip install ".[build]"
python -m PyInstaller --noconfirm --clean --onedir --windowed --name Monitor-de-Conexao run_monitor.py
```

Distribua a pasta completa `dist/Monitor-de-Conexao`. Dentro dela, abra `Monitor-de-Conexao.exe` no Windows ou `Monitor-de-Conexao` no Linux. Gere o pacote Linux para a arquitetura e as distribuições que pretende atender.

A medição usa ICMP sobre IPv4. No Linux, quando o socket ICMP local está indisponível, o app usa o utilitário `ping` do sistema. Em Wayland, o atalho depende do suporte a atalhos globais do portal do ambiente de desktop. A posição e a sobreposição dependem do compositor. O acesso com o mouse continua disponível no aplicativo e, quando suportado, na bandeja. Em ambientes com atalhos personalizados do sistema, `monitor-conexao --toggle-overlay` também alterna a faixa. [Portal de atalhos globais](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)

## Como deve funcionar

- Ao abrir a janela principal, o usuário já pode acompanhar a conexão, sem usar o terminal ou configurar o destino.
- O aplicativo pode ficar em segundo plano e usar a bandeja do sistema quando ela estiver disponível. Um atalho global mostra ou esconde uma janela flutuante por cima do aplicativo em uso. O usuário também pode reabrir o monitor clicando, sem precisar decorar um atalho.
- O usuário pode optar por **Iniciar com o sistema** em **Configurações → Geral**. A opção é aplicada ao marcar ou desmarcar. Quando iniciado dessa forma, o aplicativo fica em segundo plano com a medição pausada.
- O aplicativo só envia pings enquanto a janela principal está em primeiro plano ou a sobreposição está visível. Esconder a sobreposição pausa a medição se a janela principal também estiver fora de foco.
- A interface precisa funcionar para quem tem pouca familiaridade com computadores. O objetivo da distribuição é permitir abrir o aplicativo sem instalar Python ou executar comandos.

## Sobreposição

- A sobreposição abre como uma faixa compacta no canto superior direito. O usuário pode arrastá-la para outra posição. Ao aparecer, a faixa preserva o foco do aplicativo em uso.
- A faixa mostra o estado em texto, como **Conexão estável**, **Conexão oscilando** ou **Sem resposta**, e o tempo do último ping em milissegundos quando houver resposta.
- O botão **Detalhes** expande a faixa para mostrar quantas tentativas dos últimos 60 segundos ficaram sem resposta e o total de tentativas no período. Os detalhes começam recolhidos.
- O mesmo atalho global mostra e esconde a faixa. A combinação padrão é **Ctrl + Alt + G**. Usar Ctrl e Alt do lado esquerdo permite acionar o atalho com uma mão, sem precisar da tecla Fn. A janela principal oferece o botão **Mostrar sobreposição**, e o botão **×** na faixa permite escondê-la com o mouse.
- Em **Configurações → Sobreposição**, um controle deslizante ajusta a opacidade da faixa inteira entre **20%** e **100%**, incluindo fundo, texto, indicadores e botões. O padrão é **85%**. O aplicativo guarda o valor escolhido para as próximas sessões.

Atalho global, bandeja e sobreposição precisam ser validados nos ambientes Linux usados pelo projeto, incluindo Wayland. A janela principal deve continuar acessível pelo menu de aplicativos do sistema.

## Configurar o atalho

Em **Configurações → Atalho da sobreposição**, o usuário pode ver a combinação ativa, clicar em **Alterar**, pressionar a nova combinação e salvar. O aplicativo guarda a escolha para as próximas sessões. Se o sistema recusar o novo atalho, o aplicativo mostra um aviso e mantém o anterior, quando houver.

## Ajustar o teste de conexão

O teste já funciona com os valores padrão. Em **Configurações → Teste de conexão**, uma seção **Avançado** permite ajustar:

| Parâmetro | Padrão inicial |
| --- | --- |
| Intervalo entre pings | 1 segundo |
| Limiar para considerar uma resposta um pico | 50 ms acima da mediana das respostas anteriores no último minuto |
| Tentativas consecutivas sem retorno para mostrar **Sem resposta** | 3 |

O campo **Intervalo entre pings** aceita um valor numérico de no mínimo **100 ms (0,1 s)** e tem um seletor de unidade **ms** ou **s**. O usuário pode digitar **500** e escolher **ms**, ou digitar **0,5** e escolher **s**. Ao trocar a unidade, o campo converte o valor para preservar a duração. Se o valor for menor que o mínimo, o aplicativo avisa e pede a correção antes de salvar. **Restaurar padrões** volta a exibir **1 s**.

O monitor mostra **Testando conexão** enquanto reúne os primeiros resultados. Uma falha isolada ou um pico recente indica **Conexão oscilando**. Ao atingir o número configurado de falhas consecutivas, o estado passa a **Sem resposta**. Com respostas recentes regulares, o estado é **Conexão estável**.

**Restaurar padrões** preenche os campos da seção com os valores originais. **Salvar** aplica e guarda os valores para as próximas sessões. O limiar inicial de pico será validado com medições reais.

## Validação das configurações

- O intervalo precisa ser um número finito de pelo menos **100 ms**, após a conversão de unidade. O limiar de pico precisa ser um número finito maior que **0 ms**. A quantidade de tentativas consecutivas precisa ser um inteiro de pelo menos **1**. A opacidade precisa ficar entre **20%** e **100%**.
- O intervalo define quando enviar cada ping. O limiar de pico mede quanto o tempo de resposta subiu. Cada valor tem seu próprio limite.
- Com intervalos de **60 s ou mais**, o histórico do último minuto pode ter poucas amostras. O aplicativo mostra o ping recebido e só classifica picos quando tiver respostas anteriores suficientes. A contagem de falhas consecutivas vale ao longo da medição. Se estiver configurada em **1**, a primeira tentativa sem retorno já indica **Sem resposta**.
- Se houver um campo inválido ao salvar, o aplicativo identifica o campo, explica o valor aceito e mantém a configuração em uso. Ao carregar uma configuração salva, valores inválidos usam o padrão correspondente. A troca de atalho só é confirmada quando o sistema aceita o registro.

## Diagnóstico de rota proposto

Para uma versão posterior, a opção **Avançado → Traçar rota** executaria o traceroute uma vez por clique. O resultado exibiria o destino, os saltos observados e os tempos de resposta. A ideia é ajudar a investigar oscilações persistentes depois que o monitor apontar um problema no trajeto testado.

Um salto isolado sem resposta é inconclusivo. Alguns roteadores deixam de responder à sondagem. [Documentação do tracert](https://learn.microsoft.com/windows-server/administration/windows-commands/tracert)
