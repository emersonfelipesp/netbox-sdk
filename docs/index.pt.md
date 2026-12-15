---
hide:
  - navigation
  - toc
---

# NetBox SDK

O suporte preliminar ao NetBox 4.8 usa o schema de `v4.8.0-beta1`. Use `--netbox-version 4.8` na CLI.

**Kit NetBox com foco no SDK para Python, terminal e UIs Textual.**

O `netbox-sdk` é organizado em quatro pacotes irmãos:

- `netbox_sdk` — SDK REST NetBox independente
- `netbox_cli` — CLI com Typer
- `netbox_tui` — TUI com Textual
- `netbox_mcp` — servidor Model Context Protocol orientado por schema

O repositório expõe quatro superfícies públicas:

- `netbox_sdk` para integrações Python
- `nbx` para fluxos de CLI
- várias TUIs Textual para navegação, depuração e execução guiada de comandos
- `nbx-mcp` para acesso de agentes orientado por schema via stdio ou Streamable HTTP autenticado

O próprio pacote SDK expõe três camadas:

- `NetBoxApiClient` para controle HTTP assíncrono de baixo nível
- `api()` / `Api` para a camada de fachada assíncrona
- `typed_api()` para o cliente tipado versionado com modelos Pydantic versionados

As linhas de release estáveis e tipadas atuais do SDK são NetBox `4.7`, `4.6`, `4.5`, `4.4` e `4.3`; o padrão usa o schema oficial `v4.7.6`.
A integração contínua exercita a suíte live-NetBox contra `v4.8.0-beta1`, `v4.7.6`, `v4.7.0`, `v4.6.6`, `v4.6.3`, `v4.6.2` e `v4.5.10`.

--8<-- "snippets/documented-release-pt.md"

<div class="grid cards" markdown>

-   :material-api:{ .lg .middle } **SDK**

    ```python
    from netbox_sdk import api, typed_api
    ```

    [:octicons-arrow-right-24: Guia do SDK](sdk/index.md)

-   :material-console:{ .lg .middle } **CLI**

    ```bash
    nbx dcim devices list
    nbx dcim devices get --id 1
    ```

    [:octicons-arrow-right-24: Guia da CLI](cli/index.md)

-   :material-monitor:{ .lg .middle } **TUI**

    ```bash
    nbx tui
    nbx demo tui --theme dracula
    ```

    [:octicons-arrow-right-24: Guia da TUI](tui/index.md)

-   :material-robot:{ .lg .middle } **MCP**

    ```bash
    pip install 'netbox-sdk[mcp]'
    nbx-mcp
    ```

    [:octicons-arrow-right-24: Guia do MCP](mcp/index.pt.md)

-   :material-lightning-bolt:{ .lg .middle } **Início rápido**

    ```bash
    pip install 'netbox-sdk[all]'
    --8<-- "snippets/pip-pinned-all.txt"
    nbx init
    nbx dcim devices list
    ```

    [:octicons-arrow-right-24: Início rápido](getting-started/quickstart.md)

</div>

## Divisão do produto

- A documentação do `SDK` cobre APIs Python importáveis, camadas de requisição,
  autenticação e clientes tipados versionados.
- A documentação da `CLI` cobre a árvore de comandos `nbx`, comandos dinâmicos,
  GraphQL, perfil demo e exemplos de comandos capturados.
- A documentação da `TUI` cobre o navegador principal, a bancada do desenvolvedor,
  o construtor de CLI, o visualizador de logs e o navegador de modelos Django.
- A documentação do `MCP` cobre ferramentas, autenticação de transporte,
  segurança de mutações, resolução da linha de release e o bridge semântico de plugins.

## Padrão para contribuidores

```bash
uv sync --dev --extra cli --extra tui --extra demo --extra mcp
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
uv run pre-commit run --all-files
uv run pytest
```
