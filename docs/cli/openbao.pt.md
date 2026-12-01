# CLI OpenBao

`nbx openbao` expõe o contrato mantido de `netbox-openbao` sem acesso direto ao
OpenBao. `nbx openbao resources` imprime o catálogo sem criar um cliente. As
coleções usam somente as operações CRUD e em lote permitidas pelo contrato.
`bulk-delete` não é oferecido, porque uma exclusão em lote não carrega a
confirmação de identidade por objeto; todo `delete` exige `--confirm-identity`.

```bash
nbx openbao credentials list -q policy_id=4
chmod 600 credential-secrets.json
nbx openbao credential create --name router --credential-type ssh-keypair \
  --policy 4 --secrets-file credential-secrets.json --confirm
nbx openbao credential reveal 12 --reason "manutenção" \
  --output-file credential-12.json --confirm
nbx openbao credential rotate 12 --secrets-stdin --output-file rotate-result.json --confirm < rotation.json
nbx openbao credential stage 12 --secrets-file rotation.json --output-file stage-result.json --confirm
nbx openbao credential promote 12 --verified --output-file promote-result.json --confirm
nbx openbao credential discard 12 --confirm-identity 12 --output-file discard-result.json
nbx openbao credential versions 12 --json
nbx openbao credential assign --credential 12 --object-type dcim.device \
  --object-id 1 --purpose management --confirm
nbx openbao assignments reveal 7 --reason "manutenção aprovada" \
  --output-file assignment-7.json --confirm
nbx openbao actions credential-rotate --id 12 \
  --body-file rotation.json --confirm --json
```

Toda mutação não destrutiva e toda leitura que retorna material exige
`--confirm` antes da criação do cliente. Ações destrutivas exigem
`--confirm-identity` com o ID ou nome exato; `--confirm` e `--yes` não atendem
essa confirmação. As
opções repetidas `--query`, `--header` e `--path-param` preservam o formato do
transporte. Corpos de ações com material aceitam somente `--body-stdin`, um
`--body-file` privado do proprietário ou um prompt oculto. `--body-json` é
recusado. O arquivo deve ser regular, não pode ser link simbólico, deve ter modo
`0600` ou mais restritivo e tem limite de 1 MiB.

Respostas com material exigem `--output-file` por padrão. O destino é criado
sem seguir links simbólicos e com modo `0600`; um arquivo existente é recusado
sem `--force`. `--show-secret` funciona somente em terminal interativo.
`--json` sem arquivo de saída mostra apenas status e contagem de bytes, nunca o
corpo. `nbx call`, comandos dinâmicos de plugin e ferramentas MCP recusam ações
que retornam segredos em qualquer método e POST/PUT/PATCH com campos somente de
escrita. Leituras GET comuns continuam disponíveis. Escritas tipadas de
credenciais, material de autenticação, engines e clusters recusam `--body-json`,
exigem `--body-file` ou `--body-stdin` e ocultam segredos na prévia dry-run.

## Operação por agentes

Agentes nunca devem colocar segredos na linha de comando. Use a entrada padrão,
um arquivo JSON privado com modo `0600` ou um prompt oculto interativo.
Revelações exigem justificativa e devem gravar em arquivo dedicado com modo
`0600`. Agentes não devem usar `--show-secret`, pois sua saída padrão não é um
terminal interativo do operador.

Snapshots usam comandos dedicados e limitados:

```bash
nbx openbao snapshot download --id 3 --output-file cluster.snap --max-bytes 536870912 --confirm
nbx openbao snapshot upload --id 3 --input cluster.snap \
  --reason "recuperação de desastre" --confirmation "RESTORE SNAPSHOT primary" \
  --openbao-cluster-id raft-cluster-a --raft-index 17 --confirm-identity 3
```

O download cria o destino atomicamente com modo `0600` e recusa sobrescrever um
caminho existente sem `--force`. O upload abre o arquivo sem seguir links simbólicos, valida o
descritor e o limite de bytes e envia os quatro cabeçalhos obrigatórios a partir
das opções tipadas. Não há repetição
automática. Uma mutação com falha pode ter sido concluída; confira o estado
autoritativo do plugin antes de tentar novamente.
