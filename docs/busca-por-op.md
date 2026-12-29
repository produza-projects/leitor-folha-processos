# Plano da busca por Ordem de Produção

O Leitor passará a localizar folhas também pela Ordem de Produção (OP). O código do produto determina qual PDF abrir. A OF e a OP são formas de encontrar o produto, e o serial continua usando os primeiros sete dígitos para localizar a OF.

Este documento registra o modelo da busca e os critérios para a validação em `dev`.

## Modelo no PostgreSQL

Cada OP pertence a um único produto. Um produto pode estar associado a várias OPs e OFs. A nova tabela `ordens_producao` terá uma linha por OP e apontará diretamente para `caminhos`, onde já ficam o código do produto e o caminho do PDF.

```sql
CREATE TABLE ordens_producao (
    ordem_producao TEXT PRIMARY KEY,
    caminho_id BIGINT NOT NULL REFERENCES caminhos (id)
);
```

O tipo `TEXT` preserva letras e zeros à esquerda. A chave primária dá suporte à busca pela OP completa e impede que uma OP seja cadastrada duas vezes. Por exemplo, as OPs `00995006002` e `00995007002` e a OF `2510003` apontam para o produto `5000.001936`.

A próxima migration do Leitor criará a tabela e concederá `SELECT` à conta da aplicação e `SELECT` e `INSERT` à conta do data-sync, condicionados à existência das roles. O cadastro atual de caminhos e OFs continua sendo usado.

## Origem e formatos da OP

O data-sync lerá a OP de `ZS1010.ZS1_OP` no Protheus. A consulta abaixo mantém o recorte atual de produtos `500%` e registros ativos.

```sql
SELECT DISTINCT
    LEFT(z.ZS1_SERIAL, 7) AS ordem_fabricacao,
    RTRIM(z.ZS1_PRODUT) AS cod_produto,
    NULLIF(LTRIM(RTRIM(z.ZS1_OP)), '') AS ordem_producao
FROM dbo.ZS1010 AS z
WHERE z.ZS1_PRODUT LIKE '500%'
  AND z.D_E_L_E_T_ = '';
```

A consulta de validação no Protheus retornou zero OPs ligadas a produtos diferentes nesse recorte. A tabela reúne os três formatos da amostra, todos com 11 caracteres.

| Formato observado | Exemplo |
| --- | --- |
| Onze dígitos | `01055504001` |
| Cinco dígitos, uma letra maiúscula e cinco dígitos | `10128J01001` |
| Prefixo `ITB` ou `TIX` seguido de oito dígitos | `TIX07501001` |

O padrão abaixo valida o código completo.

```text
^(?:[0-9]{11}|[0-9]{5}[A-Z][0-9]{5}|(?:ITB|TIX)[0-9]{8})$
```

O sync usará esses formatos na validação inicial em `dev` e separará valores vazios de valores fora do padrão. Se a carga encontrar outros formatos, eles serão conferidos antes de ampliar a regra.

## Sincronização

1. Processar os pares distintos de OP e produto, inclusive quando a OF da linha já existir no PostgreSQL. O fluxo de OF continua atendendo linhas sem OP.
2. Resolver o `caminho_id` pelo código do produto, reutilizando o cadastro em `caminhos`.
3. Inserir cada OP nova associada a um único produto. Quando a OP já apontar para o mesmo produto, manter o registro. Com a mesma origem, uma segunda execução deve inserir zero OPs.
4. Se a origem associar uma OP a produtos diferentes, registrar a divergência. Para OP nova, aguardar a conferência antes de inserir. Para OP existente, preservar o vínculo cadastrado e registrar o produto divergente.
5. Registrar totais de OPs inseridas, já cadastradas, vazias, fora do formato e com divergência de produto. O tratamento automático de correções e cancelamentos na origem depende de uma definição posterior.

## Busca no Leitor

A tela enviará o código completo para `GET /buscar/{serial}`. A identificação do tipo de código ocorre antes de extrair a OF dos primeiros sete dígitos.

| Entrada | Resolução |
| --- | --- |
| Código do produto | Consulta `caminhos` pelo código exato. |
| OF de sete dígitos | Consulta `ordens_fabricacao` e segue o `caminho_id`. |
| OP | Consulta `ordens_producao` pela OP completa e segue o `caminho_id`. |
| Serial | Extrai a OF dos sete primeiros dígitos e usa a busca por OF. |

Quando a mesma entrada for reconhecida como OP e serial, a busca compara as folhas localizadas. Se ambas levarem ao mesmo PDF, a folha abre uma vez. Se levarem a folhas diferentes, o Leitor informa a ambiguidade e orienta a buscar pela OF ou pelo produto.

A busca por OP usa a contagem já adotada pelo painel de tempo economizado. A solicitação inicial gera o registro, e a abertura ou recarga do PDF mantém a contagem.

## Validação em dev

A ordem de ativação é **migration → data-sync → conferência da carga → Leitor**. Usar os digests das imagens de `dev` e seguir o procedimento do `server-infra`, com `--check --diff` antes de cada ativação via Ansible. [Procedimento de migrations](https://github.com/produza-projects/server-infra/blob/main/docs/database-migrations.md)

| Verificação | Resultado esperado |
| --- | --- |
| Migration e permissões | A chave primária impede repetir uma OP. O Leitor lê a tabela e o sync lê e insere. |
| Carga inicial | As duas OPs do produto `5000.001936`, as OPs ligadas a OFs antigas e os valores com letras são cadastrados sem perder zeros à esquerda. |
| Reexecução | Com a mesma origem, zero novas OPs. Vazios, formatos inválidos e divergências aparecem nas contagens do sync. |
| Divergência de produto | Uma OP nova com produtos conflitantes fica pendente. Um vínculo existente é preservado. |
| Busca | OP, OF, produto e serial encontram a folha esperada. Os testes de serial usam valores simulados. |
| OP inexistente e entrada ambígua | A interface informa a ausência da folha ou a ambiguidade, conforme o caso. |
| Painel de tempo economizado | Uma busca bem-sucedida por OP soma uma consulta e uma folha localizada. Recarregar o PDF mantém os totais. |

A promoção para `prod` fica para depois da validação em `dev`. A busca por OP e o painel de tempo economizado podem seguir na mesma janela, mantendo a ordem de ativação validada.
