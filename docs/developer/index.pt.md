# Guia do desenvolvedor

Documentação técnica para contribuidores e quem constrói em cima do `netbox-sdk`.

- [Arquitetura](architecture.md) — mapa de módulos, direção de dependências entre os três pacotes, fluxo de dados e empacotamento
- [Internos do SDK](sdk-internals.md) — como os módulos de cliente, config, esquema, fachada, cache e serviços funcionam internamente
- [Integração com proxbox-api](integration-with-proxbox-api.md) — factory de sessão, helpers REST, concorrência, cache, retentativa e padrões de integração do mundo real
- [Integração de pacotes](package-integration.md) — extras PyPI, `netbox_sdk` / `netbox_cli` / `netbox_tui`, regras de import
- [Princípios de design](design-principles.md) — convenções alinhadas a SOLID para este repositório
- [Padrão de composição Textual](textual-composition.md) — diretriz de composição estilo React para widgets Textual
- [Geração de documentação](docgen.md) — sistema de captura de comandos e fluxo de CI
- [Suporte de IDE](ide-support.md) — workspace do VS Code, Pylance via marcadores PEP 561 e gates duplos `ty` + `pyright`

## Gates de qualidade para pull requests

Pull requests do Gitea direcionados a `main` executam
`.gitea/workflows/ci.yml` sem segredos no runner isolado
`ci-untrusted-python312`. O gate verifica o ambiente travado, a política dos
workflows, ty, Pyright, pre-commit em todos os arquivos, a suíte mock offline
completa, todos os módulos de segurança do SDK/CLI/TUI, MkDocs estrito,
metadados da distribuição e um smoke test do wheel instalado. Ele não pode
publicar, implantar, enviar commits ou acessar um serviço NetBox real.

O GitHub continua responsável pelas matrizes Python 3.13–3.14 e NetBox real. O
Gitea valida `refs/pull/<N>/head`; a proteção da branch deve exigir que o head do
PR esteja atualizado com `main`, além de exigir todos os contextos terminais.
Um job na fila com `runner_id: 0` é evidência ausente e nunca deve ser tratado
como aprovação.

## Fronteira do publicador privado

Builds de candidatos, versões finais e pós-lançamentos usam
`ci-untrusted-python312`, mas a selagem confiável exige
`release-builder` e a publicação com credencial exige `release-publisher`.
Essas duas filas não executam código de pull requests. O publicador busca a tag
canônica exata anonimamente, reconstrói wheel e sdist duas vezes com ferramentas
travadas e compara os bytes com os arquivos selados antes de expor a credencial
na etapa final. O SHA-256 do manifesto do selo é transmitido entre jobs e
recalculado antes da publicação. O gatilho aceita somente tags canônicas
`vX.Y.ZrcN`, `vX.Y.Z` e `vX.Y.Z.postN`. Toda tag deve apontar para o commit
exato da `main` canônica, e tags finais e pós-lançamento também devem ser
anotadas. Uma versão já existente no registro privado
sempre causa falha fechada, e a leitura final deve corresponder à versão, aos
arquivos, aos tamanhos e aos digests selados. Não há importação histórica; a
versão final `0.0.13` não publicada foi substituída pela `0.0.14`.
