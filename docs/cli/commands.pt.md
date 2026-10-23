# Comandos

Todos os comandos `nbx` de nível superior. Execute qualquer comando com `--help` para a lista completa de opções.

---

## `nbx init`

Configuração interativa do perfil default. Solicita URL NetBox, chave do token,
segredo do token e timeout. Salva em `~/.config/netbox-sdk/config.json`.

Arquivos antigos `~/.config/netbox-cli/config.json` ainda são lidos automaticamente se uma
nova config NetBox SDK ainda não foi gravada.

```bash
nbx init
```

Qualquer comando que precise de conexão também dispara esse prompt automaticamente se a config estiver ausente.

---

## `nbx config`

Exibe a configuração do perfil default atual.

```bash
nbx config
nbx config --show-token   # revela chave e segredo do token
```

**Opções**

| Flag | Descrição |
|------|-------------|
| `--show-token` | Inclui chave e segredo do token na saída (texto plano) |

---

## `nbx test`

Testa a conectividade com a instância NetBox configurada (perfil default). Também
verifica se existe um build do grafo de modelos Django para a versão NetBox detectada,
usado pelo `nbx dev django-model`.

```bash
nbx test
nbx test --fetch    # clonar e construir do GitHub se nenhum build correspondente for encontrado
```

**Opções**

| Flag | Descrição |
|------|-------------|
| `--fetch` / `-f` | Se não existir um build de modelo Django para a versão detectada, clonar do GitHub e construí-lo automaticamente |

---

## `nbx groups`

Lista todos os grupos de app OpenAPI disponíveis no esquema integrado.

```bash
nbx groups
```

A saída é um nome de grupo por linha: `circuits`, `core`, `dcim`, `extras`, `ipam`, `plugins`, `tenancy`, `users`, `virtualization`, `vpn`, `wireless`.

---

## `nbx resources GROUP`

Lista todos os recursos dentro de um grupo de app.

```bash
nbx resources dcim
nbx resources ipam
```

---

## `nbx ops GROUP RESOURCE`

Mostra todas as operações HTTP (método, caminho, ID da operação) para um recurso específico.

```bash
nbx ops dcim devices
nbx ops ipam prefixes
```

A saída é uma tabela Rich com colunas: **Method**, **Path**, **Operation ID**.

---

## `nbx call METHOD PATH`

Faz uma requisição HTTP explícita a qualquer caminho da API NetBox.

```bash
nbx call GET /api/status/
nbx call GET /api/dcim/sites/ --json
nbx call GET /api/dcim/sites/ --markdown
nbx call POST /api/ipam/ip-addresses/ --body-json '{"address":"192.0.2.1/24","status":"active"}' --dry-run
nbx call POST /api/ipam/ip-addresses/ --body-json '{"address":"192.0.2.1/24","status":"active"}' --confirm
nbx call PUT /api/dcim/devices/1/ --body-file ./device.json --confirm
```

**Opções**

| Flag | Descrição |
|------|-------------|
| `-q` / `--query KEY=VALUE` | Parâmetro de query string (repetível) |
| `-H` / `--header KEY=VALUE` | Cabeçalho da requisição (repetível) |
| `--body-json TEXT` | Corpo JSON inline da requisição |
| `--body-file PATH` | Caminho para arquivo JSON como corpo |
| `--json` | Saída JSON bruta em vez de tabela Rich |
| `--yaml` | Saída YAML |
| `--markdown` | Respostas da API como Markdown com tabelas primeiro |
| `--dry-run` | Pré-visualiza `POST`, `PUT`, `PATCH` ou `DELETE` sem criar cliente nem enviar a requisição |
| `--confirm` | Confirma uma requisição `POST`, `PUT`, `PATCH` ou `DELETE` |

`--json`, `--yaml` e `--markdown` são mutuamente exclusivos.
`--dry-run` mostra localmente método e caminho normalizados, além de query,
cabeçalhos e corpo JSON analisados. Campos com formato de credencial em query,
cabeçalhos e corpo são ocultados recursivamente, inclusive nomes com
delimitadores, camel/acrônimos e maiúsculas compactas como `X-API-Key`,
`clientAPIKey`, `XAPIKEY` e `ssh_private_key`; objetos e arrays vazios
explícitos continuam visíveis como `{}` e `[]`, em vez de serem confundidos
com corpo ausente. A opção é recusada para métodos de leitura e não pode ser
combinada com `--confirm`.
Métodos de escrita são recusados sem `--confirm` ou
`NETBOX_SDK_CONFIRM_WRITE=1` no ambiente do processo `nbx`.
Caminhos com barra invertida literal ou separador codificado por porcentagem
(`%2F` ou `%5C`, em qualquer combinação de maiúsculas/minúsculas) são rejeitados
antes do cache ou da rede; passe valores de query por `-q` em vez de
incorporá-los em `PATH`.

---

## `nbx rpc ...`

O `netbox-rpc` é um plugin oficialmente suportado. `nbx rpc` expõe as nove
coleções REST com a política exata de mutação e todas as ações personalizadas:

```bash
nbx rpc procedures available --target-type dcim.device --json
nbx rpc procedures commands --id 6 --json
nbx rpc intents run --id 2 --assigned-object-type dcim.device --assigned-object-id 42 --params-json '{"service_slug":"nginx"}' --confirm
nbx rpc netbox-plugin-allowlist list --json
nbx rpc executions create --body-json '{"procedure_id":6,"assigned_object_type":"dcim.device","assigned_object_id":42,"params":{}}' --confirm
nbx rpc executions wait --id 100 --timeout 300 --interval 2 --json
nbx rpc executions events --id 100 --json
nbx rpc executions approve --id 100 --reason reviewed --confirm
nbx rpc executions reject --id 100 --reason unsafe --confirm
nbx rpc executions cancel --id 100 --confirm
```

Configurações suportam apenas list/get/patch; execuções suportam
list/get/create e as ações do ciclo de vida; eventos são somente leitura. As
demais coleções RPC expõem o CRUD padrão mais `bulk-update`, `bulk-patch` e
`bulk-delete` na coleção. Todo POST personalizado e escrita em lote exige a
confirmação compartilhada antes da construção do cliente. A espera é limitada
e termina em `succeeded`, `failed`, `cancelled`, `rejected` ou `expired`;
`approved` não é terminal. O servidor continua sendo a autoridade para
permissões, admissão por JSON Schema, restrições de alvo e aprovação.

---

## `nbx proxbox resources`

Lista o catálogo dedicado do `netbox-proxbox` como tabela Rich colorida ou
JSON. O catálogo inclui caminhos de comando, categorias, ações suportadas,
caminhos de API e status somente leitura.

```bash
nbx proxbox resources
nbx proxbox resources --json
```

---

## `nbx proxbox ops RESOURCE`

Mostra operações HTTP de um recurso Proxbox. `RESOURCE` pode ser uma chave do
catálogo como `firewall/rules`, um caminho de comando como
`operations/deletion-requests` ou o nome do recurso de plugin.

```bash
nbx proxbox ops firewall/rules
nbx proxbox ops operations/deletion-requests --json
```

---

## `nbx proxbox <família> <recurso> ACTION`

Executa comandos CRUD Proxbox baseados no catálogo. Recursos graváveis expõem
`list`, `get`, `create`, `update`, `patch` e `delete`; recursos somente leitura
registram apenas ações de leitura. Ações de escrita aceitam prévia com
`--dry-run`.

```bash
nbx proxbox endpoints proxmox list -q name=pve-prod
nbx proxbox endpoints proxmox create --body-json '{"name":"pve-prod"}' --confirm
nbx proxbox firewall rules patch --id 7 --body-json '{"enabled":false}' --confirm
nbx proxbox operations deletion-requests get --id 12
nbx proxbox firewall rules patch --id 7 --dry-run --body-json '{"enabled":false}'
```

Veja [Proxbox](proxbox.md) para famílias de recursos e exemplos completos de
workflow.

---

## `nbx proxbox tui`

Lança a bancada Textual focada em Proxbox. Ela usa o mesmo editor de requisições
e painéis de resposta do `nbx dev tui`, mas começa no catálogo Proxbox estável e
desativa descoberta ao vivo de plugins.

```bash
nbx proxbox tui --confirm
nbx proxbox tui --theme dracula --confirm
nbx proxbox tui --theme
```

A abertura exige `--confirm` ou `NETBOX_SDK_CONFIRM_WRITE=1`. Cada POST, PUT,
PATCH ou DELETE dentro da bancada então requer um diálogo de confirmação
separado para aquela requisição exata.

---

## `nbx proxbox sync [ENDPOINT]`

Dispara um job de sincronização pelo plugin `netbox-proxbox` e transmite
Server-Sent Events até o job reportar conclusão. `ENDPOINT` é opcional; pode ser
a chave primária de um endpoint Proxmox ou o nome exato do endpoint. Omita para
sincronizar todos os endpoints Proxmox configurados.

```bash
nbx proxbox sync --confirm
nbx proxbox sync pve-prod -t virtual-machines -t storage --confirm
nbx proxbox sync 12 -t all --job-name nightly-proxbox-sync --confirm
nbx proxbox sync --json --confirm
```

A visão ao vivo mostra o job agendado, barras de progresso por fase, eventos
recentes do stream e um resumo final autoritativo. Depois que o stream termina,
a CLI busca `/api/core/jobs/{job_id}/` e combina erros do job e entradas de log
em nível de erro com erros transmitidos para não perder mensagens SSE removidas
por throttling no servidor.
Se o stream SSE expirar, desconectar ou falhar na validação de protocolo após o
agendamento, a CLI busca o job e, se ele ainda não for terminal, consulta o
mesmo `job_id` dentro do orçamento restante de `--timeout`. Um job concluído
com sucesso continua bem-sucedido e expõe a perda do stream como aviso; um job
com falha ainda relata seus erros autoritativos, enquanto um job em execução
sem resultado confirmado é identificado explicitamente para evitar sync
duplicado. Se a busca autoritativa falhar, os erros JSON preservam o `job_id`
conhecido; inspecione esse job existente antes de tentar ou reagendar novamente.

**Opções**

| Flag | Descrição |
|------|-------------|
| `-t` / `--type TEXT` | Slug de tipo de sync Proxbox. Repita para múltiplos tipos. Padrão: `all` |
| `--job-name TEXT` | Nome opcional do job NetBox |
| `--timeout FLOAT` | Segundos máximos para o stream SSE e consultas de recuperação (padrão: `7200`) |
| `--json` | Ignora a UI ao vivo e emite JSON `{job_id,status,ok,errors,warnings,summary}` |
| `--confirm` | Confirma o agendamento do job de sincronização real |

Tipos válidos: `virtual-machines`, `storage`, `vm-disks`, `vm-backups`,
`vm-snapshots`, `devices`, `network-interfaces`, `vm-interfaces`,
`ip-addresses`, `sdn`, `backup-routines`, `replications`, `task-history` e
`all`. O tipo `all` não pode ser combinado com nenhum outro tipo.

---

## `nbx proxbox sync-types`

Imprime os slugs de tipo de sync aceitos por `nbx proxbox sync`.

```bash
nbx proxbox sync-types
```

---

## `nbx graphql QUERY`

Executa uma consulta GraphQL contra a API NetBox.

```bash
# Consulta simples
nbx graphql "{ sites { name } }"

# Consulta com variáveis
nbx graphql "query($id: Int!) { device(id: $id) { name } }" --variables '{"id": 1}'

# Consulta com variáveis key=value
nbx graphql "query($name: String!) { devices(name: $name) { id } }" --variables name=sw01

# Várias variáveis (repita -v / --variables)
nbx graphql "query($a: Int!, $b: Int!) { __typename }" -v a=1 -v b=2

# Saída JSON
nbx graphql "{ sites { name } }" --json
```

**Opções**

| Flag | Descrição |
|------|-------------|
| `--variables` / `-v TEXT` | Variáveis GraphQL: um objeto JSON, ou repita para vários pares `key=value` |
| `--json` | Saída JSON bruta em vez de tabela formatada |
| `--yaml` | Saída YAML |

Veja [GraphQL](graphql.md) para exemplos e orientação focados.

---

## `nbx graphql tui`

Lança o explorador GraphQL interativo dedicado e executor de consultas.

```bash
nbx graphql tui
nbx graphql tui --theme dracula
nbx graphql tui --theme

nbx demo graphql tui
nbx demo graphql tui --theme dracula
```

Esta TUI carrega introspecção de esquema GraphQL da instância NetBox atual,
permite navegar campos raiz e seus argumentos, inserir esqueletos de consulta/filtro/paginação
no editor e executar consultas GraphQL arbitrárias com variáveis JSON opcionais.

**Opções**

| Flag | Descrição |
|------|-------------|
| `--theme` | Listar temas (sem argumento) ou lançar com nome de tema específico |

Veja [GraphQL](graphql.md) e [TUI GraphQL](../tui/graphql.md) para o fluxo completo.

---

## `nbx tui`

Lança o navegador Textual interativo principal.

```bash
nbx tui
nbx tui --theme dracula
nbx tui --theme          # listar temas disponíveis
```

**Opções**

| Flag | Descrição |
|------|-------------|
| `--theme` | Listar temas (sem argumento) ou lançar com nome de tema específico |

Veja [Guia da TUI](../tui/index.md) para o fluxo do navegador principal.

---

## `nbx logs`

Imprime logs estruturados recentes da aplicação a partir do arquivo de log compartilhado.

```bash
nbx logs
nbx logs --limit 500     # carregar até 500 entradas (padrão: 200)
nbx logs --source
```

**Opções**

| Flag | Padrão | Descrição |
|------|---------|-------------|
| `--limit` | `200` | Número máximo de entradas de log a carregar |
| `--source` | desligado | Incluir detalhes módulo/função/linha |

Novas instalações gravam logs em `~/.config/netbox-sdk/logs/netbox-sdk.log`, com
leituras de compatibilidade de arquivos de log antigos do `netbox-cli` quando presentes.

Para o visualizador de logs Textual em tela cheia, use `nbx tui logs`.

---

## `nbx dev tui`

Lança a TUI de bancada de requisições do desenvolvedor contra seu perfil default.

```bash
nbx dev tui
nbx dev tui --theme dracula
nbx dev tui --theme          # listar temas disponíveis
```

Esta visão é voltada à exploração da API e construção de requisições em vez do fluxo padrão de navegação/resultados.
Quando você lança a mesma visão via `nbx demo dev tui`, a CLI atualiza automaticamente tokens v1 demo expirados se credenciais demo foram salvas durante `nbx demo init`.

**Opções**

| Flag | Descrição |
|------|-------------|
| `--theme` | Listar temas (sem argumento) ou lançar com nome de tema específico |

---

## `nbx dev http`

Auxiliares HTTP orientados ao desenvolvedor para explorar caminhos e operações arbitrários da API.

```bash
nbx dev http paths
nbx dev http ops --path /api/dcim/devices/
nbx dev http get --path /api/status/
nbx dev http patch --path /api/dcim/devices/ --id 7 --body-json '{"status":"active"}' --confirm
```

`post`, `put`, `patch` e `delete` exigem `--confirm` ou
`NETBOX_SDK_CONFIRM_WRITE=1`; `get`, `paths` e `ops` não exigem.

Use `nbx dev http --help` e os helps dos subcomandos para a matriz completa de opções.

---

## `nbx cli tui`

Lança a TUI de construtor de comandos guiado.

```bash
nbx cli tui
nbx demo cli tui
```

Útil quando você quer explorar a árvore de comandos visualmente e executar um
comando `nbx` montado sem sair do terminal.

---

## `nbx dev django-model`

Auxiliares para contribuidores: analisar, cachear, buscar e navegar
os modelos Django internos do NetBox.

```bash
nbx dev django-model build
nbx dev django-model fetch --auto
nbx dev django-model tui
```

---

## `nbx docs generate-capture`

Gera os artefatos de captura de comandos seguros para documentação usados pelas páginas de referência MkDocs.
A geração de documentação só usa o perfil demo e nunca deve rodar contra produção.

```bash
nbx docs generate-capture
```

**Opções**

| Flag | Padrão | Descrição |
|------|---------|-------------|
| `-o` / `--output` | `docs/generated/nbx-command-capture.md` | Caminho de saída Markdown |
| `--raw-dir` | `docs/generated/raw/` | Diretório para arquivos JSON por comando |
| `--markdown` | ligado | Anexar `--markdown` a capturas compatíveis |
| `-j` / `--concurrency` | `4` | Número de workers de captura paralelos |

Veja [Geração de documentação](../developer/docgen.md) para o guia completo.

---

## `nbx docs generate-tui-simulation`

Gera capturas SVG com dados de fixture do navegador principal da TUI NetBox em
múltiplos temas e estados. A saída é usada pelo site e páginas de documentação
que incorporam visualizações da TUI em estilo interativo.

```bash
nbx docs generate-tui-simulation
```

**Opções**

| Flag | Padrão | Descrição |
|------|---------|-------------|
| `-o` / `--output` | `docs/generated/tui-simulation/main-browser.json` | Destino do JSON de manifesto |
| `--assets-dir` | Diretório pai de `--output` | Diretório de destino dos SVGs |

O comando grava um arquivo JSON de manifesto e um arquivo SVG por combinação
`(tema × estado)` em `docs/generated/tui-simulation/`. Os temas e estados
renderizados são definidos em `netbox_cli/tui_simulation.py`. Diferente do
`generate-capture`, este comando usa dados de fixture e não requer uma instância
NetBox ativa nem credenciais demo.

Veja [Geração de documentação](../developer/docgen.md) para o pipeline completo.

## Módulo de status somente leitura

O SDK fornece uma interface de linha de comando não interativa que evita a
inicialização normal de logs, reparo de configuração e descoberta do `nbx`:

```bash
python -I -B -m netbox_sdk.readonly_status
python -I -B -m netbox_sdk.readonly_status --profile monitoring
```

Mantenha as duas opções: `-I` isola a inicialização do Python e `-B` impede a
escrita de cache de bytecode. A operação lê somente o perfil existente selecionado
em `$XDG_CONFIG_HOME/netbox-sdk/config.json`, ou no diretório normal de configuração
do usuário quando XDG_CONFIG_HOME está ausente. Não usa o diretório legado, outro
perfil, credenciais do ambiente ou login interativo como alternativa. Não cria
nem altera perfis, caches, diretórios de logs, modelos ou esquemas. Os comandos
normais do `nbx` mantêm seu comportamento atual.

Este caminho exige suporte Linux a abertura sem seguir links e sem atualizar
atime. O perfil deve pertencer ao usuário atual, ser um arquivo regular privado
com um único link e modo 0400 ou 0600, e ter diretório pai privado com leitura e
busca pelo proprietário (modo 0500 ou 0700). Links simbólicos, ancestrais inseguros,
documentos mistos planos/aninhados, objetos malformados, chaves duplicadas e JSON
não finito são recusados. Um documento legado plano seleciona somente `default`;
um documento aninhado seleciona exatamente o perfil nomeado. Prepare os perfis
separadamente pelo fluxo normal de configuração. A operação nunca repara
permissões ou configurações ausentes.

O perfil deve conter credenciais completas, origem HTTPS explícita e
`ssl_verify: true`. Substituições de URL, token e TLS pelo ambiente são ignoradas.
A operação faz somente GET `/api/status/`, pelo transporte do SDK, com prazo de
dez segundos, limite de 64 KiB, codificação identity e TLS verificado. Não segue
redirecionamentos, repete conexões, troca o formato do token ou renova autenticação.
A telemetria opcional não é executada nesse caminho.
Campos Content-Type, Content-Encoding ou Content-Length repetidos na resposta
são recusados antes da conversão dos cabeçalhos originais para um dicionário.

O sucesso retorna um objeto JSON compacto com `schema`, `ok`, `http_status`,
`tls_verified`, `profile_sha256`, `netbox_version`, `python_version` e `plugins`.
Metadados opcionais ausentes de Python ou plugins são null. Retorna somente
versões e identificadores limitados; outros campos são omitidos. Essas observações
não certificam compatibilidade nem autorizam implantação. Falhas retornam somente
`schema`, `ok: false` e um código fechado em `error`, com saída 1. Credenciais,
conteúdo do perfil, caminhos, origens, corpos e exceções não são expostos.
`--help` é local e não faz requisição.
