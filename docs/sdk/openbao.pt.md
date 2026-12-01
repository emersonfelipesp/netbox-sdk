# SDK OpenBao

`netbox_sdk.openbao` é o contrato mantido do SDK para `netbox-openbao`. Ele
contém um inventário fixo das doze coleções REST do plugin e de todas as ações
personalizadas expostas pelo commit `43a9a42` do branch develop do
netbox-openbao. O catálogo inclui `auth-material`, `ssh-public-keys`, revelação
por atribuição, configurações singleton, descoberta de tipos de objeto e
resolução de objetos. A descoberta dinâmica continua
disponível para plugins desconhecidos, mas não é a autoridade para esta
superfície sensível à segurança.

```python
from netbox_sdk.openbao import OpenBaoClient

openbao = OpenBaoClient(client)
await openbao.request_resource("credentials", "create", payload={
    "name": "router-admin",
    "policy": 4,
    "credential_type": "ssh-key",
    "generate_ssh_key": True,
    "ssh_key_type": "ed25519",
})
```

A geração de chave SSH no servidor faz parte da criação padrão de credenciais.
A chave privada continua sendo somente de escrita e não é representada por uma
ação separada. A rota `credential.quick-add-ssh` coordena a operação atômica.

Todas as requisições ignoram o cache. Respostas com material secreto devem ser
consumidas uma única vez e não podem ser registradas, persistidas ou incluídas
em mensagens de exceção. O SDK não repete essas operações automaticamente;
após uma falha de transporte, verifique o estado do servidor antes de repetir
uma mutação.

`is_openbao_material_response_path()` e `is_openbao_secret_write_path()` são a
fronteira compartilhada do despacho genérico. Elas decodificam percentuais,
reduzem barras duplicadas, resolvem segmentos de ponto e comparam sem diferenciar
maiúsculas de minúsculas. Superfícies genéricas recusam ações que retornam
segredos em qualquer método e POST/PUT/PATCH que transportam segredos. Respostas
GET comuns não incluem campos somente de escrita e continuam disponíveis e
armazenáveis em cache. Somente respostas com material são excluídas do cache.

Uma resposta HTTP `404` ou `405` de uma ação gera
`OpenBaoCapabilityError` com o nome da ação. O cliente nunca tenta outra rota ou
método. A revelação de credenciais usa POST por padrão no SDK e aceita somente
POST na CLI, evitando colocar a justificativa na query string.

Snapshots Raft usam `download_snapshot()` e `upload_snapshot()`, com limites
explícitos de bytes e transporte `application/octet-stream`. O upload exige
`reason`, a `confirmation` exata, `openbao_cluster_id` e `configuration_index`,
que formam os quatro cabeçalhos obrigatórios da restauração. Rotas aninhadas
usam parâmetros nomeados restritos a um único segmento seguro. Permissões,
digests, confirmações, justificativas e validações do servidor continuam sendo
a autoridade final.
