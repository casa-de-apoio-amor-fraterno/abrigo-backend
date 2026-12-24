# Pessoa

Origem (Delphi — abrigo-legacy):
- Unit: `fonte/Unt/Pessoa/` (`untFrmManutencaoPessoa`, `untDtmManutencaoPessoa`,
  `untFrmConsultaPessoa`, `untDtmConsultaPessoa`)
- Telas relacionadas: avaliação social (`untFrmManutencaoAvaliacaoSocial`),
  composição familiar (`untFrmManutencaoComposicaoFamiliar`), relatório
  (`untFrmRelatorioPessoa`)
- Banco: tabela `pessoa`

## Campos reais (confirmados via `untFrmManutencaoPessoa.dfm` e o
`CREATE TABLE` do dump de produção `sgf_abrigo`, 2026-09-09)

`id_pessoa` (int, PK), `id_estado`/`id_municipio`/`id_hospital` (int, FK),
`nome` (varchar(60), obrigatório), `data_nascimento` (date, obrigatório),
`rg` (varchar(15)), `cpf` (varchar(11)), `profissao` (varchar(60)),
`cartao_sus` (varchar(60)), `endereco` (varchar(60)), `ponto_referencia`
(varchar(60)), `telefone` (varchar(60)), `ativo` (varchar(3) 'Sim'/'Não',
obrigatório — modelado como `boolean` no schema novo), `observacao` (text),
`tipo` (varchar(12), obrigatório — ver decisão abaixo, não migrado),
`acompanhamento_social` (text), `data_cadastro` (date, obrigatório).

**Correção em relação a uma suposição anterior:** eu havia descartado a
coluna `ativo` por ela não aparecer no formulário de manutenção
(`untFrmManutencaoPessoa.dfm`) — o dump real de produção mostra que ela
existe e é obrigatória. O model novo tem `ativo: bool`, e `GET /api/pessoas`
só lista pessoas ativas por padrão.

## Decisão de design: removendo o campo `tipo`

O legado tem um campo `pessoa.tipo` (radio group com três opções fixas:
**Paciente / Acompanhante / Emprestimo** — `untFrmManutencaoPessoa.dfm`,
`edtTipoPessoa`), tratado como um atributo **permanente** da pessoa.

**Isso não faz sentido no domínio real:** o papel de uma pessoa (paciente,
acompanhante, ou tomadora de um empréstimo) é contextual a um evento
específico — uma estadia ou um empréstimo — não uma característica fixa da
pessoa. A mesma pessoa pode ser paciente numa estadia e acompanhante de
outra pessoa em outra ocasião.

**Evidência de que o próprio legado sentiu esse problema:** a tabela
`estadia` ganhou depois sua própria coluna `tipo_pessoa` (migração de
2026-09-03, `Scripts/Atualização Março 2026/Add coluna tipo pessoa na
tabela estadia.sql`), duplicando o conceito — e pior, migrando dados
existentes com um heurística frágil (`UPDATE estadia SET tipo_pessoa =
'Acompanhante' WHERE observacao LIKE '%acompanha%'`), o que é evidência de
que amarrar o papel à pessoa, e não ao evento, gerou dado inconsistente.

**Decisão:** `app/features/pessoas/models.py` **não tem** campo `tipo`.
Quando a feature `estadias` for implementada, `tipo_pessoa` (paciente /
acompanhante) vive em `Estadia`, como enum de verdade (não `VARCHAR` livre).
"Emprestimo" não deveria ser um tipo de pessoa: qualquer pessoa pode estar
associada a um empréstimo ativo via a FK em `Emprestimo.id_pessoa` — não
precisa de nenhum campo em `Pessoa` para isso.

Ao migrar os dados existentes: o valor de `pessoa.tipo` só é relevante para
saber que emparelhamento paciente/acompanhante existia (tabela de
acompanhamento com `id_paciente`/`id_acompanhante`) — isso deve ser
reconciliado com `estadia.tipo_pessoa` na migração de dados, não recriado
como coluna no schema novo.

## Tipo:
Cadastro (+ sub-rotinas de avaliação social e composição familiar, que devem
ficar restritas ao perfil de assistente social conforme anotado em
`abrigo-legacy/CasaApoio.txt`)

## Dependências a analisar antes de migrar por completo:
- Vínculo com `Estadia` (que herda o papel contextual, ver acima)
- Vínculo com `Emprestimo` (pessoa como tomadora de item emprestado)
- `id_hospital`/`id_municipio`/`id_estado` são FKs pra tabelas que ainda não
  foram mapeadas no backend novo — hoje ficam como inteiros soltos
- Regras de acesso: avaliação social e composição familiar só para
  assistente social (regra de negócio ainda não implementada no legado)

## `data_cadastro` opcional (achado ao testar o ETL, 2026-09-10)

O `CREATE TABLE` legado tem `data_cadastro date NOT NULL DEFAULT
'0000-00-00'` — parecia seguro modelar como `date` obrigatório. Ao restaurar
o dump real de produção pra testar `app/scripts/etl_migracao.py` de ponta a
ponta, o ETL falhou: **444 de 5.326 pessoas (~8,3%) têm
`data_cadastro = '0000-00-00'` de verdade** (o `DEFAULT` nunca foi
substituído por um valor real nesses cadastros). `data_zerada_para_none`
mapeia isso pra `NULL` (não existe no Postgres), mas o model exigia
`NOT NULL`. Corrigido: `Pessoa.data_cadastro` agora é `date | None`
(`alembic/versions/0009_pessoa_data_cadastro_nullable.py`). `data_nascimento`
segue `NOT NULL` — 0 registros zerados nessa coluna no dado real.

## Foto (feature nova, 2026-09-11)

O legado capturava a foto da pessoa pela webcam na tela de manutenção
(`untFrmManutencaoPessoa.pas`, componente DevExpress `TdxCameraControl`) e
salvava como arquivo `.bmp` **em disco**, fora do banco — caminho
`<pasta do executável>\pessoas\<id_pessoa>.bmp`, sem nenhuma coluna
correspondente na tabela `pessoa` (confirmado no `CREATE TABLE` do dump —
não existe `foto`/`caminho_imagem`). Havia também uma segunda tela,
`untFrmConsultaEstadiaFoto.pas` ("Consulta com Foto" de Estadia), que lia
os mesmos arquivos `.bmp` do disco só pra exibição num grid — não migrada
ainda (ver gap conhecido em `abrigo-frontend/docs/atividades.md`).

**Sem dado real pra migrar:** os arquivos ficavam na máquina onde o Delphi
rodava, fora do dump de produção e do controle de versão — greenfield, não
migração.

**Decisão (2026-09-11, confirmada com o usuário):** foto vira **BLOB no
Postgres** (`Pessoa.foto: bytes | None`, `LargeBinary`), não arquivo em
disco nem storage externo — mais simples de operar (cai no mesmo backup do
banco, sem pasta separada pra gerenciar) e adequado ao volume (uma foto
pequena por pessoa, ~5.300 pessoas). `foto_content_type` guarda o mime type
enviado pelo navegador (`image/jpeg`/`image/png`/`image/webp` — únicos
aceitos, `service.TIPOS_FOTO_PERMITIDOS`), limite de 5MB por imagem
(`service.TAMANHO_MAXIMO_FOTO_BYTES`).

A foto **não entra** em `PessoaResponse`/`PessoaResumoResponse` como bytes
(pesado demais pra listagem) — só um `tem_foto: bool` computado
(`Pessoa.tem_foto`, property no model). Os bytes reais ficam atrás de
endpoints próprios: `GET /api/pessoas/{id}/foto` (retorna a imagem crua,
404 se não tiver), `PUT /api/pessoas/{id}/foto` (multipart/form-data,
substitui a foto existente) e `DELETE /api/pessoas/{id}/foto` (remove).
Migração `alembic/versions/0011_pessoa_foto.py`.

## Contatos (2026-09-11) — normalização de telefone

`pessoa.telefone` no legado é `varchar(60)`, um único `TcxDBTextEdit`
(`untFrmManutencaoPessoa.dfm`) sem `EditMask`/`MaxLength`, sem campos
separados de DDD/tipo — texto livre puro. O dado real de produção mostra
o resultado disso: múltiplos números no mesmo campo, nome de quem atende
misturado, e observações embutidas. Exemplos reais (dump `sgf_abrigo`):

- `'9 9980-0546 - Josiane  Contato familar - 069-9919-7124'`
- `'(42)9857-1037/(42)99989-5775'`
- `'42-98818-3580 Sidney        98827-3809 esposa'`
- `'Silvano 47-99961-3678       Casa 47-99917-8100'`
- `'47-99950-1938        p/ recado 47-3622-2982'`
- `'3522 5571 ou 88450659'` (usa "ou" como separador)
- Formatos inconsistentes: com/sem DDD, com/sem hífen/parênteses, 8 ou 9
  dígitos.

O mesmo padrão existe em `voluntario.telefone` (ver
`app/features/voluntarios/voluntario.legacy.md`) — nenhuma outra entidade
do sistema tem campo de telefone/contato.

**Decisão (2026-09-11, confirmada com o usuário):** telefone vira tabela
própria, `PessoaContato`/`VoluntarioContato` (uma tabela dedicada por
entidade — não uma tabela `contato` genérica com FK polimórfica —, mesmo
padrão de sub-recurso já usado em `EstadiaAcompanhante`/`EmprestimoItem`).
Campos: `numero`, `nome_contato` (opcional — quem atende naquele número,
ex. "Esposa", "Sidney"), `observacao` (opcional), `principal` (bool, qual
número aparece na listagem). `Pessoa.telefone_principal`/
`Voluntario.telefone_principal` (properties) expõem o contato principal
(ou o primeiro cadastrado) pra listagem/consulta sem quebrar
`PessoaResumoResponse`/`VoluntarioResumoResponse`.

**Migração dos dados existentes:** o usuário optou por tentar separar
automaticamente os múltiplos números por texto livre, mesmo sabendo do
risco de ambiguidade (nome colado no número, "ou" como separador etc.).
`app/scripts/etl/transformacoes.parse_contatos()` faz isso via heurística
best-effort: quebra o texto em segmentos por separadores comuns (2+
espaços, `/`, `" ou "`, `;`, quebra de linha), tenta reconhecer um trecho
numérico (8 a 11 dígitos) em cada segmento, e trata o texto ao redor do
número como `nome_contato` (descartando palavras de ruído tipo "ou"/
"recado"/"p/"). **Nunca descarta informação silenciosamente**: quando um
segmento não parece ter um número reconhecível, ele vira um contato com o
texto original inteiro em `numero` e uma `observacao` sinalizando revisão
manual — a equipe pode limpar isso depois pela tela nova, em vez de perder
o dado ou o parser inventar um número errado. Ver
`tests/test_etl_transformacoes.py` pros casos reais cobertos por teste.

Integrado em `app/scripts/etl_migracao.py` (`_carregar_contatos`) — roda
automaticamente como parte do ETL principal (MySQL legado -> Postgres
novo), lendo o `telefone` bruto de cada linha de `pessoa`/`voluntario` e
inserindo os contatos derivados. Migração `0012_pessoa_voluntario_contato`
cria as tabelas (aditiva); `0013_remove_telefone_pessoa_voluntario`
remove a coluna antiga — **só deve ser aplicada depois de confirmado que
o ETL já rodou** (documentado no docstring da própria migração).

## Contato obrigatório, Cartão SUS e empréstimos em aberto (2026-12-21)

Pedidos da equipe:

- **Ao menos um contato.** Criar sem contato é recusado (422) e o último
  contato não pode ser removido (409). Pessoas antigas sem contato continuam
  abrindo e aparecendo na lista, mas só podem ser salvas depois de ganhar um
  (409). O filtro `sem_contato` ajuda a encontrá-las. No auto-cadastro, o
  telefone passou a ser obrigatório; solicitação antiga sem telefone só é
  aprovada se quem aprova informar um contato.
- **Cartão SUS saiu das telas e da API.** A coluna e os dados continuam no
  banco, e salvar a pessoa não mexe neles. Apagar a coluna é uma etapa
  separada, porque não tem volta.
- **Empréstimos em aberto na lista.** `GET /api/pessoas` traz
  `emprestimos_abertos`: empréstimo ativo com algum item não devolvido (item
  legado sem situação conta como não devolvido).

## Trava no nascimento (regra nova, 2026-12-24)
A data de nascimento não pode ser futura nem ter mais de 120 anos (`app/core/datas.py`), também
no cadastro feito pelo paciente. Só a data nova ou alterada é conferida. Na carga de 2026-09-09,
13 das 5.326 pessoas têm nascimento no futuro e 38, há mais de 120 anos: continuam editáveis.

## Status:
- Mapeado com campos reais. Endpoint de consulta (`GET /api/pessoas`) com
  busca por nome/CPF implementado. Cadastro/edição implementados no backend;
  tela de cadastro no frontend ainda não (só a consulta). ETL testado de
  ponta a ponta contra o dump real de produção (ver
  `docs/migracao-postgres.md`).

## Cadastro único no CAAF (feature nova, 2026-12-22)

O nome e o CPF são do cadastro `pessoa` do CAAF. O Abrigo guarda o código
(`caaf_id`) e uma cópia dos dois. Nenhum outro dado do atendido sai daqui.

- Cadastrar uma pessoa, aprovar uma solicitação e corrigir nome ou CPF gravam nos
  dois lugares. Sem o CAAF, nada é salvo. Os outros campos não dependem dele.
- A ligação entre setores é só por CPF igual. Se o nome não confere, a equipe
  confere e confirma, e passa a valer o nome do CAAF.
- Nenhuma tela diz que a pessoa está em outro setor.
- CPF novo precisa ser válido e não pode estar em outra ficha ativa.
- Correção de nome feita em outro setor chega ao abrir a ficha.
- Ficha desativada passa a ligação para a nova ficha com o mesmo CPF.

**Cadastros antigos:** são ligados quando alguém os salva. No dump de 2026-09-09,
341 de 5.326 têm CPF inválido e 127 CPFs estão em mais de uma ficha (em 34, com
nomes diferentes). Essas fichas continuam podendo ser salvas, mas só são ligadas
depois que a equipe corrige o CPF ou o deixa só na ficha certa. A API também
desativa uma ficha, mas as telas ainda não têm esse botão. Não há ligação em
massa: nome que não confere precisa de alguém para conferir. O filtro "Conferir
CPF" da lista (`conferir_cpf`) mostra essas fichas, com o motivo, e deixa as
repetidas uma embaixo da outra.
