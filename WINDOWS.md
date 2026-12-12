# Emily no Windows

Guia de manutenção da Emily para Windows 11 (branch `port-windows`). Explica de
onde vem o código que roda, como testar, compilar e instalar, e quais erros já
custaram caro. Atualizado em 12/12/2026, versão 1.1.74. A 1.1.72 foi a primeira
publicada da fonte única.

`WINDOWS_BUILD.md` descreve o build antigo, feito a partir de um ZIP gerado no
Fedora. Ele continua valendo para os pré-requisitos e o funcionamento do
instalador. Para o resto, use este guia.

## Uma fonte só

O código da Emily do Windows sai inteiro desta pasta. O `Emily.exe` é compilado
dela pelo PyInstaller, e nada roda por cima do exe instalado.

| O quê | Onde |
|---|---|
| Fonte (este repositório) | `%LOCALAPPDATA%\Emily\fonte-github` |
| Emily instalada | pasta indicada no atalho `Emily.lnk` da área de trabalho |
| Dados pessoais (memória, agenda, `.env`, conversas) | `%LOCALAPPDATA%\Emily` |
| Sessões de programação e tarefas pendentes | `%USERPROFILE%\.local\share\emily` |
| Log ao vivo | `%USERPROFILE%\.emily_log.txt` (gira para `.1` em 5 MB) |

Para saber qual versão está instalada, abra `_internal\windows-release.json` na
pasta da Emily instalada.

### O que não fazer

- **Não edite os arquivos da Emily instalada à mão.** Até 1.1.70, as correções
  eram copiadas para `_internal\.emily-python-local\<versão>` e para `.py`
  soltos em `_internal`, e nunca voltavam para a fonte. Com isso, três versões
  diferentes do código rodavam ao mesmo tempo, e a fonte ficou 24 commits atrás
  do que estava em uso. Hoje toda mudança entra primeiro na fonte, com commit, e
  chega à instalação pelo `aplicar_local.py` ou por um build.
- **Não crie outra cópia do código.** As pastas `%LOCALAPPDATA%\Emily\fonte`,
  `%LOCALAPPDATA%\Emily-port-windows-source` e `%LOCALAPPDATA%\Programs\Emily`
  foram apagadas em 10/12. `editor_interface.destinos()` ainda procura a `fonte`
  como reserva, caso esta pasta suma.

A sobreposição (`pyi_rhook_emily._EmilyOverrides`) continua sendo o jeito
rápido de atualizar, desde que ela só receba o que já está na fonte com
commit. Há dois caminhos que escrevem nela:

- `aplicar_local.py`, descrito abaixo, que sempre parte da fonte;
- `instalacao_local.py`, chamado quando a Emily termina uma sessão de
  programação nela mesma. Ela aplica a mudança na `fonte-github` e instala os
  mesmos arquivos por cima. Confira se a mudança da sessão tem commit antes de
  rodar o `aplicar_local.py` ou um build.

Para saber se a instalação e a fonte divergiram, rode `python aplicar_local.py`
sem argumentos. Ele mostra tudo o que a fonte tem e a instalação não.

## Laço do agente

Uma resposta com ferramentas passa por estes módulos:

- `modelo.py`, `conversar_com_ferramentas()`: laço principal. Monta o contexto,
  chama `llm.chamar_com_ferramentas`, executa as ferramentas, revisa a resposta
  e decide se continua.
- `orcamento_agente.py`: decide o que conta como avanço. Para a tarefa depois de
  8 repetições sem avanço ou 600 s sem atividade.
- `controle_programacao.py`: fases TRABALHANDO, RECUPERANDO e PAUSADA das tarefas
  de código. Não existe no Fedora.
- `laco_ferramentas.py`: executa as ferramentas e barra chamadas idênticas.
- `contexto_ferramentas.py`: decide quanto do resultado de cada ferramenta volta
  ao modelo (`recibos_para_modelo`).
- `trabalho_codigo.py`: pendências de uma tarefa de código ("editou e não
  testou", plano, diff revisado).
- `llm.py` e `limites_modelos.py`: provedores, rotas e janela de cada modelo.
  O provedor vem de `EMILY_PROVEDOR_LLM` no `.env`. No Windows ele é o
  `omniroute`, servido pelo gateway do Kiro em `127.0.0.1:20135`.

### Correções de 09/12/2026

O GPT 6.2 e até o Opus 5.5 entravam em loop ou pausavam no meio das tarefas, o
que nunca acontecia no Fedora. As causas foram mudanças feitas pelo Codex. Elas
foram revertidas para o critério do Fedora:

1. **Leitura não é estagnação.** As travas anti-loop de `controle_programacao.py`
   e `orcamento_agente.py` contavam leitura e investigação como "sem avanço" e,
   ao retomar, voltavam a tarefa para a fase de recuperação. Teste:
   `testes/test_pausa_investigacao_windows.py`.
2. **O contexto não é podado a cada volta.** `compactar_trilha` rodava em toda
   volta e o histórico era economizado abaixo do limite, então a Emily esquecia
   o que tinha lido e lia de novo, sem fim. Agora o contexto só é compactado
   quando a janela enche. `recibos_para_modelo` passou de 1.200 para 8.000
   tokens, e `TOKENS_SAIDA_CODIGO` de 8.192 para 32.000, o valor do Fedora.
   Teste: `testes/test_contexto_esquecimento_windows.py`.
3. **No máximo 3 respostas retidas.** Quando a Emily rodava o teste num comando
   combinado (`pytest ... | Select-String`), a pendência "editou e não testou"
   nunca saía. O portão de `modelo.py` retinha a resposta final para sempre, ela
   escrevia "chegou vazia" e o controle pausava a tarefa. Hoje,
   `RETENCOES_MAXIMAS_RESPOSTA = 3`: depois de 3 cobranças, a resposta sai e a
   Emily diz o que faltou. Teste: `testes/test_retencao_resposta_windows.py`.
   Desde 10/12 isso vale também para pedido de implementação. Antes, "nenhuma
   alteração confirmada" retinha a resposta até o controle pausar a tarefa. A
   tarefa continua pendente, para o "continua" retomar.

### Pesquisa e gateway do Kiro (10/12/2026)

- O gateway do Kiro (`127.0.0.1:20135`) injeta uma ferramenta `web_search` em
  toda chamada OpenAI. Na revisão de uma resposta, o modelo pesquisava de novo e
  o gateway devolvia resultados de busca no lugar do JSON: "Não consegui validar
  minha resposta agora". Agora `llm.ProvedorOpenAI` manda
  `X-Emily-No-Web-Search: 1` para a porta 20135, e o gateway local
  (`kiro/routes_openai.py`) pula a injeção quando recebe esse cabeçalho. A
  Emily pesquisa pela Brave (`pesquisa.py`). Um `git pull` do gateway pode
  desfazer a parte dele, e então o erro volta.
- As travas de pesquisa do commit `6472d89` (no máximo 3 buscas por pedido,
  pesquisa rápida encurtada, "uma fonte basta") foram revertidas para o
  comportamento do Fedora. Continua só o teto de chamadas da Brave por
  pesquisa, que protege a cota grátis de cerca de 1.000 chamadas por mês.
- **Pesquisa unificada.** A busca do Kiro (`fontes_extras.kiro_busca`) roda de
  graça junto com a Brave. Ela usa o `web_search` nativo do gateway, que chama
  a busca direto, sem gastar uma resposta do modelo. O Kiro acha cerca de 10
  sites com uma ou duas frases cada. A Brave acha 2 ou 3 com trechos longos.
  `pesquisa._ler_paginas_kiro` lê as páginas que só o Kiro achou (2, 3 ou 5,
  conforme a profundidade) e garante a elas lugar no resultado. Muitos sites de
  jogos respondem 403 do Cloudflare para leitura sem navegador, então nem toda
  página abre. Desliga com `EMILY_PESQUISA_KIRO=0` no `.env`. Se o gateway
  estiver fora, a pesquisa segue só com a Brave.
- O leitor de páginas andava em círculo quando um site redirecionava `/pagina`
  para `/pagina/`, porque a validação de endereço tirava a barra de novo. Agora
  `_validar_url_publica` devolve o endereço original.

Ao mexer no laço, desconfie de qualquer trava nova que conte leituras, consultas
ou respostas como falta de avanço. Foi esse tipo de trava, empilhado, que
causou os loops.

## Testes

Rode a partir da raiz do projeto:

```powershell
python testar_windows.py
python testar_windows.py testes/test_trabalho_codigo.py -q
```

`testar_windows.py` desliga a leitura do `.env`, porque os testes não aceitam
o provedor de verdade, e liga o HOME isolado do `testes/conftest.py`, para os
testes nunca gravarem nos dados reais. Sem argumentos, ele roda os testes do
laço do agente.

Falhas conhecidas em 10/12/2026, com o conjunto padrão em 103 aprovados e 5
falhas: `test_retomada_acoes.py::test_checagem_de_rumo_nao_finge_ser_o_vitor` e 4
testes de `test_retomada_tarefa.py`. Elas também falham no `port-windows` de
antes da unificação e não fazem parte do portão do CI.

O CI só gera o instalador se o portão de testes do job `instalador` passar
(`.github/workflows/windows.yml`, `pytest -x`). Antes de publicar, rode o mesmo
portão com o Python do build, que tem todas as dependências (sem o `discord`,
16 testes de voz falham só por import):

```powershell
.venv-build\Scripts\python testar_windows.py -x -q <arquivos do portão>
```

Em 10/12 ele deu 275 aprovados. Os testes que cobravam as travas revertidas em
09/12 foram reescritos para o critério do Fedora: leitura e replanejamento com
resultado novo não pausam, não há teto de voltas, e a resposta sai depois de 3
cobranças também em pedido de implementação.

Um teste que passa a falhar fora dessa lista é uma regressão.

## Atualizar sem compilar

Para mudanças em `.py` do app e nas pastas `web/`, `static/`, `img/`,
`assets/`, `emily-gateway-service/`, `memoria_unificada/` e `emily_cloud/`:

```powershell
git commit ...                       # só o que tem commit é aplicado
python aplicar_local.py              # mostra o que vai mudar, sem gravar
python aplicar_local.py --aplicar    # ensaia, aplica e reabre a Emily
python aplicar_local.py --desfazer   # volta ao que estava antes
```

O script compara o commit atual com o commit de que o exe instalado saiu. O
build grava esse commit em `_internal\.emily-build-commit`, e cada aplicação
grava a nova base em `_internal\.emily-aplicado-local.json`. Os `.py` vão para
a pasta de sobreposição e os outros arquivos vão direto para `_internal`. Antes
de gravar, o próprio exe importa os módulos (`EMILY_PREFLIGHT`). Se falhar, nada
muda. Cada aplicação guarda um backup em `%LOCALAPPDATA%\Emily\backups\aplicar-local-*`.
O número da versão não muda até o próximo build.

Desde a 1.1.72 o build grava o commit sozinho, então `--base` só é necessário
numa instalação compilada antes disso.

O script recusa e lista como "build" o que não funciona por sobreposição:
`requirements*.txt`, arquivos `.spec`, `installer/`, `windows-build/`,
`.github/` e os módulos que rodam antes do hook (`pyi_rhook_emily.py`,
`emily_bootstrap.py`, `emily_acesso_windows.py`).

## Compilar

Faça um build quando o `aplicar_local.py` listar algo como "build", quando
quiser testar o pacote completo ou antes de publicar. Publicar não exige build
local, porque o CI compila sozinho.

Pré-requisitos, uma vez só:

- Python 3.13 x64, Inno Setup 6.6 ou mais novo, e `ffmpeg` no PATH
  (`winget install Gyan.FFmpeg.Essentials`).
- O instalador offline do WebView2 em
  `windows-build\MicrosoftEdgeWebView2RuntimeInstallerX64.exe`
  (<https://go.microsoft.com/fwlink/?linkid=2124701>).
- Um ambiente só para o build:

```powershell
py -3.13 -m venv .venv-build
.venv-build\Scripts\python -m pip install -r requirements-windows.txt
```

Para cada versão, escolha um número maior que o instalado e rode:

```powershell
powershell -ExecutionPolicy Bypass -File windows-build\build-local.ps1 -Versao 1.1.72
```

O script pede a senha mestra, a mesma da tela de entrada da Emily. Ele copia o
`.env` de `%LOCALAPPDATA%\Emily` para a raiz durante o build e, no fim, apaga o
`.env` e o `windows-build\acesso-privado.json`, mesmo se o build falhar. A senha
só cifra o `.env` dentro do pacote e não vai para o disco. O build valida o exe
(`EMILY_PREFLIGHT`, `--browser-preflight` e `--gateway-preflight`) e gera
`dist\installer\Emily-Setup-<versão>.exe`. Na primeira vez ele baixa o Chromium
do Playwright (cerca de 700 MB) e leva de 15 a 25 minutos.

O CI faz o mesmo build a cada push em `port-windows`
(`.github/workflows/windows.yml`), com a versão `1.1.<número da execução>`, e
publica uma release. Por isso, um build local não deve usar um número que o CI
vá gerar depois com outro código.

## Instalar

Feche a Emily, inclusive o ícone da bandeja e o gateway (`Emily.exe --gateway`,
que roda sem janela). O instalador não consegue fechar o gateway: com
`/VERYSILENT` ele cancela a instalação e desfaz tudo ("Some applications could
not be shut down" no log). Para fechar só os processos da Emily:

```powershell
Get-CimInstance Win32_Process | ? { $_.ExecutablePath -like '*\Emily.exe' } | % { Stop-Process -Id $_.ProcessId -Force }
```

Depois rode o instalador na pasta atual da Emily:

```powershell
dist\installer\Emily-Setup-1.1.72.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="<pasta da Emily instalada>"
```

O `[InstallDelete]` do `installer\emily.iss` apaga o `_internal` antigo inteiro,
incluindo qualquer `.emily-python-local`. Os dados em `%LOCALAPPDATA%\Emily`
ficam intactos. No fim, o instalador abre a Emily e o gateway.

Antes de instalar, guarde uma cópia da pasta da Emily instalada, em outro
disco se o C: estiver cheio. Para voltar atrás, feche a Emily e copie a cópia
de volta.

Depois de instalar, confira:

- a versão em `_internal\windows-release.json`;
- a linha `===== Emily iniciada` e a linha `[UI] interface web de pé` no log;
- se a interface e o gateway (porta 5000) respondem.

## Mensagens conhecidas no log

Estas aparecem desde antes da 1.1.71 e não indicam problema no código:

- `[SYNC-DESKTOP] ... ConnectTimeout ... emily-hiucksam.duckdns.org`: a ponte do
  Fedora está fora do ar.
- `[CODIGO] sincronia adiada: RuntimeError`: a Oracle (`163.176.97.174:22`) não
  responde. Essa sincronia gravava na pasta `fonte`, que não existe mais.
- `[GATEWAY] não consegui iniciar o supervisor`: aparece em todo reinício.
- `[UI] pet não encontrado: ...sprite_flutuante.py`: o pet procura o script
  dentro de `_internal`, e o build não o coloca lá.
- `[NOTIF] ... wdm-lock-chromedriver-win64`: trava antiga em
  `%USERPROFILE%\.wdm`, deixada em 28/09.

Sinais de problema no laço: `Pausei a tarefa`, `Intervenção automática`,
`ANTI-LOOP`, `recusando repetição`, `Erro inesperado no laço de ferramentas`.

## Publicar

O Vitor testa a versão instalada e só depois pede para publicar. Publicar é um
push normal em `port-windows`, sem reescrever o histórico. O CI
(`.github/workflows/windows.yml`) roda o portão de testes Python, os testes da
extensão e os testes da interface (`node testes/*.js`), compila, ensaia a
instalação e cria a release `windows-v1.1.<número da execução>` com o
instalador, o índice e o pacote da atualização por arquivo. A Emily instalada
oferece **Atualizar e reiniciar** quando vê uma release maior.

Antes do push, rode aqui as três partes dos testes. Se uma delas falhar, o CI
para antes de criar a release:

```powershell
$env:PYTHONUTF8 = '1'
python testar_windows.py -x -q <arquivos do portão>
node testes\test_progress_sequence.js   # e os outros da etapa "Testes da interface"
```

O `.venv-build` não existe mais nesta máquina. O Python do sistema não tem
`discord.py`, `discord-ext-voice-recv` nem `fish-audio-sdk`, e sem eles uns 15
testes de voz falham com `ModuleNotFoundError`, embora passem no CI. Para rodar
o portão inteiro aqui, instale esses pacotes numa pasta à parte e aponte o
`PYTHONPATH` para ela:

```powershell
python -m pip install --target "$env:TEMP\emily-test-deps" discord.py==2.7.1 discord-ext-voice-recv==0.5.2a179
python -m pip install --target "$env:TEMP\emily-test-deps" --no-deps fish-audio-sdk==1.3.0
$env:PYTHONPATH = "$env:TEMP\emily-test-deps"
```

Os testes de node precisam do `jsdom`. O `NODE_PATH` pode apontar para o
`node_modules` de `%USERPROFILE%\.local\share\emily\programacao\_runtime-node\*`.

O número da versão é o `run_number` do workflow, não um campo do código. Uma
execução que falha também gasta um número.

Releases: em 10/12/2026 ficaram só a 1.1.72 e as duas anteriores (1.1.70 e
1.1.69), para voltar atrás se for preciso. As tags de todas as versões
continuam no repositório. O atualizador só olha a release mais nova, então
apagar releases antigas não afeta quem atualiza. O CI não assina o instalador
enquanto as variáveis `EMILY_SIGNING_*` não estiverem configuradas, e o
Windows mostra "Editor desconhecido" ao instalar manualmente.

A Emily, quando termina uma sessão de programação nela mesma, também só
publica com pedido explícito (`publicar: true` em `programacao_finalizar_emily`).
