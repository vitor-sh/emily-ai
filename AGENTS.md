# Instruções para agentes (Emily, Claude Code)

Leia antes de mexer neste repositório. O guia completo do Windows está em
`WINDOWS.md`.

## Onde fica cada coisa

- Fonte única: `%LOCALAPPDATA%\Emily\fonte-github` (este repositório,
  `vitor-sh/emily-ai`). Branch publicada: `port-windows`.
- A Emily instalada que o Vitor usa é a pasta do atalho `Emily.lnk`. Hoje é
  `%USERPROFILE%\.local\share\emily\programacao\a251673adfed4cefa7e2a9b57deae7a9\validacao-final-1.1.25`.
  Mudança só na fonte não aparece ao reiniciar: aplique com
  `python aplicar_local.py --aplicar` (só o que tem commit) ou pela sessão de
  programação.

## Publicar uma release

Só quando o Vitor pedir, depois de testar.

1. Confira o que vai entrar: `git status`, `git fetch --tags origin` e
   `git log --oneline windows-v1.1.<última>..HEAD`. A última release:
   `gh release list -L 3`.
2. Rode o portão do CI aqui, como comando próprio:
   - Python: a lista de arquivos da etapa "Testes de acesso e retomada antes de
     publicar" do `.github/workflows/windows.yml`, com `python testar_windows.py`,
     `PYTHONUTF8=1` e `PYTHONPATH=%TEMP%\emily-test-deps` (dependências de voz;
     veja `WINDOWS.md`, seção Publicar).
   - Node: os testes das etapas "Testes da extensão" e "Testes da interface"
     com `NODE_PATH` apontando para o `node_modules` de
     `%USERPROFILE%\.local\share\emily\programacao\_runtime-node\*`.
3. Commit: o git daqui não tem identidade. Use
   `git -c user.name=Vitor -c user.email=emily@local commit -F <arquivo>` e
   grave a mensagem num arquivo UTF-8 sem BOM. Uma here-string passada direto
   pelo PowerShell quebra nas aspas.
4. `git push origin HEAD:port-windows`, sempre fast-forward e nunca force.
   Depois `git branch -f port-windows HEAD` se estiver em outro ramo local.
5. O workflow "Port Windows" roda sozinho (~20 min) e cria a release
   `windows-v1.1.<run_number>` com o `Emily-Setup`, o índice e o pacote da
   atualização por arquivo. **A versão é o `run_number`**, não um campo do
   código. Confira a próxima com `gh run list --workflow windows.yml -L 1`. Uma
   execução que falha também gasta um número. Commit com `[skip ci]` não gera
   release (use em mudança só de documentação).
6. Acompanhe com `gh run watch <id> --exit-status`. Se falhar,
   `gh run view <id> --log-failed`.
7. O CI publica uma nota genérica. Troque pelas notas reais com
   `gh release edit windows-v1.1.<n> --notes-file <arquivo>`. As notas abrem
   com a frase da atualização por arquivo e listam por área tudo desde a
   release anterior, em português e sem jargão.
8. Confira `gh release view windows-v1.1.<n>` (3 anexos) antes de anunciar.

O `gh` já está autenticado como `vitor-sh`. O repositório antigo
`vitor-sh/emily-windows` não é mais usado para releases.
