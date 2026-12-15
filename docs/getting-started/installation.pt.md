# Instalação

O suporte preliminar ao NetBox 4.8 usa o schema de `v4.8.0-beta1`. Use `--netbox-version 4.8` na CLI.

O `netbox-sdk` requer Python 3.13 ou mais recente e oferece suporte ao Python 3.13 e 3.14.

--8<-- "snippets/documented-release-pt.md"

## Via PyPI

Somente SDK:

```bash
pip install netbox-sdk
```

O pacote base já inclui as dependências necessárias para o SDK assíncrono e o
SDK tipado versionado, incluindo `pydantic` e `email-validator`.

CLI:

```bash
pip install 'netbox-sdk[cli]'
```

TUI:

```bash
pip install 'netbox-sdk[tui]'
```

Servidor MCP:

```bash
pip install 'netbox-sdk[mcp]'
```

Tudo:

```bash
pip install 'netbox-sdk[all]'
```

Instalações fixas para a versão documentada (mesmos extras, versão exata):

```bash
--8<-- "snippets/pip-pinned-sdk.txt"
--8<-- "snippets/pip-pinned-cli.txt"
--8<-- "snippets/pip-pinned-tui.txt"
--8<-- "snippets/pip-pinned-all.txt"
```

## Com a ferramenta uv

```bash
uv tool install --force 'netbox-sdk[cli]'
nbx --help
```

Fixado à versão documentada:

```bash
--8<-- "snippets/uv-pinned-cli.txt"
nbx --help
```

## A partir do código-fonte

```bash
git clone https://github.com/emersonfelipesp/netbox-sdk.git
cd netbox-sdk
uv sync --dev --extra cli --extra tui --extra demo --extra mcp
uv run nbx --help
```

## Suporte ao SDK tipado

O repositório inclui bundles OpenAPI versionados e modelos Pydantic gerados para
NetBox `4.7`, `4.6`, `4.5`, `4.4` e `4.3`. A linha 4.7 padrão é gerada a partir do schema oficial `v4.7.6`. Não é necessário executar geração de código
localmente. A CI testa o SDK contra `v4.8.0-beta1`, `v4.7.6`, `v4.7.0`, `v4.6.6`, `v4.6.3`, `v4.6.2` e `v4.5.10`.

## Type hints na IDE

Os quatro pacotes instalados (`netbox_sdk`, `netbox_cli`, `netbox_tui`,
`netbox_mcp`) trazem
marcadores `py.typed` (PEP 561). Pylance, Pyright e outros editores compatíveis
com PEP 561 resolvem tipos automaticamente a partir da wheel instalada — sem
configuração extra. Veja o guia do desenvolvedor
[Suporte de IDE](../developer/ide-support.md) para o workspace de contribuidor
e os gates duplos no pre-commit.

## Qual instalação escolher?

- `pip install netbox-sdk` se você só precisa do SDK Python
- `pip install 'netbox-sdk[cli]'` se você quer o comando `nbx`
- `pip install 'netbox-sdk[tui]'` se você quer lançar TUIs Textual a partir do
  pacote em um ambiente Python existente
- `pip install 'netbox-sdk[mcp]'` se você quer o servidor `nbx-mcp` por stdio ou
  Streamable HTTP
- `pip install 'netbox-sdk[all]'` se você quer todas as interfaces disponíveis localmente

## Fluxo do contribuidor

```bash
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
uv run pre-commit run --all-files
uv run pytest
```

## Automação demo opcional

O `nbx demo init` usa Playwright. O runtime do navegador deve ser instalado separadamente:

```bash
uv tool run --from playwright playwright install chromium --with-deps
```
