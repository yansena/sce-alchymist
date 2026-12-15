# Conciliador de Vendas — Varejo Fácil × Safra × Banco

Programa de linha de comando (cmd) para Windows. Cruza, por dia:

1. **Relatório de Vendas** (Varejo Fácil — "Resumo de Vendas", por formato de pagamento)
2. **Recebimento de Cartões / Pix** (Safra — CSV, layout simples ou completo com `NumeroConta`/gravame)
3. **Extrato bancário** (PDF do ASA já validado; também lê OFX e CSV/XLSX)

e responde: *a venda foi feita? a operadora processou? o banco recebeu o valor correto?*

## Como usar

1. **Primeira vez:** dê dois cliques no `conciliador.exe` baixado. Ele se instala sozinho em `Documentos\Conciliador`
   (com a subpasta `Resultados`), copia a si mesmo para lá e cria o atalho **Conciliador** na Área de Trabalho. Depois use
   sempre o atalho; o arquivo baixado pode ser apagado. Ao baixar uma versão mais nova, abra-a uma vez: ela atualiza a cópia
   instalada (nunca volta para uma versão mais antiga). Se a pasta já tem um `conciliador.exe` mas **não** tem o `instalado.json`
   (apagado ou ilegível), o programa não consegue saber a versão instalada: por segurança **mantém** o `.exe` existente (para
   nunca rebaixar a versão), avisa na abertura e não atualiza. Para forçar a atualização, apague `conciliador.exe` da pasta e
   abra o novo arquivo de novo. A cada instalação/atualização o `config.exemplo.json` é regravado com os padrões da versão;
   o seu `config.json` **nunca** é alterado pelo programa.
2. Na janela, escolha **Crédito, Débito, Pix ou Todas**.
3. **Arraste os arquivos** para a janela (ou use "Selecionar…"). Pode soltar um por vez ou todos juntos, em qualquer ordem:
   o programa reconhece cada um pelo conteúdo. Para **Pix** (ou "Todas") solte também o extrato do banco que recebe o Pix;
   vários extratos são aceitos.
4. Com os três tipos carregados, clique em **PROCESSAR CONCILIAÇÃO**. O resultado aparece na janela, com botões para abrir o
   relatório, o arquivo de pendências e a pasta `Resultados` (em `Documentos\Conciliador`, igual em todos os computadores).

**Versão de console** (`conciliador-cli.exe`, para automação ou quem prefere o cmd):
```
conciliador-cli --opcao debito vendas.xls recebimentos.csv extrato.pdf
```
Sem argumentos, ela abre um menu e pede para arrastar os arquivos para o cmd. `--saida` troca a pasta dos relatórios
(se a pasta não puder ser usada, o programa recusa em vez de gravar em outro lugar). O console nunca se instala sozinho.
Os arquivos são reconhecidos pelo conteúdo, com a mesma regra da janela; soltar um segundo relatório do Varejo Fácil ou do
Safra **substitui** o anterior e o programa avisa.

**Códigos de saída do console** (úteis em automação):

| Código | Significado |
|---|---|
| `0` | conciliação concluída (ou `--versao`) |
| `1` | não foi possível processar (arquivo corrompido, layout desconhecido, falha ao gravar o relatório...) em modo direto |
| `2` | uso incorreto: `--config` inexistente/inválido, `--saida` não gravável, ou faltam arquivos em modo direto/entrada encerrada |
| `130` | interrompido pelo usuário (Ctrl+C) ou entrada encerrada durante o menu |

## Limites de segurança dos arquivos

Para não travar nem esgotar a memória, arquivos fora destes limites são recusados com uma mensagem em português
(exporte um período menor): **50 MB** por arquivo; **200.000 linhas** por CSV/XLSX/XLS; **300 páginas** por PDF;
**60 segundos** para extrair o texto de um PDF; planilhas XLSX com mais de **200 MB descomprimidas** ou taxa de compressão
acima de **100:1** (arquivo suspeito/"zip bomb"). Planilhas Excel só são abertas com a biblioteca de segurança `defusedxml` ativa.

## Como o cruzamento funciona

| Etapa | Chave | Resultado |
|---|---|---|
| Varejo Fácil × Safra | **dia da venda** + modalidade (soma dos formatos de pagamento) | OK / DIVERGENTE / SÓ NO VAREJO FÁCIL / SÓ NA OPERADORA |
| Safra × Banco (cartões) | **data de pagamento × bandeira × tipo** (débito pré-pago separado) = 1 lançamento no extrato | OK / PAGO EM OUTRA DATA / VALOR DIVERGENTE / NÃO LOCALIZADO NO BANCO |
| Banco × Safra | lançamentos de crédito do extrato que ninguém explica | SEM REGISTRO NA OPERADORA |
| Pix | cada Pix (valor líquido ou bruto) **ou** o total do dia — o programa descobre qual é o formato do extrato | idem |

Tolerância de arredondamento: R$ 0,05 por lote (ou R$ 0,01 por transação do lote). Todos os valores são comparados em
centavos inteiros (sem erro de arredondamento).

Detalhes do casamento Safra × Banco: um crédito só confirma um lote da **mesma conta** (quando o extrato informa a conta; CSV/XLSX
não informam e então não restringem; a conta do Safra pode vir sem o prefixo da agência, mas `23184` **não** casa com `123184`).
Se sobrar, no mesmo dia, um lote e um lançamento de valor próximo, o de valor mais próximo é pareado como **VALOR DIVERGENTE**
somente se a diferença for de **no máximo 10% do maior dos dois valores** (chave `faixa_divergente` do `config.json`, de 0,01 a
0,5; padrão 0,10), **sempre**, inclusive com 1 lote e 1 lançamento (R$ 10 x R$ 5.000 não são pareados: ficam NÃO LOCALIZADO NO BANCO
e SEM REGISTRO NA OPERADORA). Quando o dia tem mais de 12 lotes ou 12 lançamentos livres, a etapa de combinação (um crédito pagando vários
lotes, ou o contrário) **não é tentada** e o programa avisa. Valor líquido **negativo** no Safra (estorno/ajuste) não é tratado
como recebimento zerado: aparece como `ESTORNO / VALOR NEGATIVO`, com alerta.

**Estornos/ajustes** têm balde próprio, sempre visível (Resumo do Excel, resumo do console e arquivo de pendências): **não contam
como confirmado nem como falha** (não são crédito esperado no banco). O "Esperado pelo Safra" já os desconta, e a manchete do
Resumo nunca diz "todos confirmados" quando há estorno. No arquivo de pendências aparecem como tipo `ESTORNO` (total à parte, fora
do valor dos furos) e o dia com estorno **não** é contado como dia sem pendência: entra em "Por dia de venda" explicando a origem.

Outros avisos que o programa dá: linhas duplicadas no CSV do Safra (removidas), NSU do Pix corrompido pelo Excel
(`8,69966E+11`), recebimento **zerado** no Safra (possível gravame/cessão), Safra pagando em conta cujo extrato não foi
enviado, vendas de dias fora do período de algum relatório, e relatório do Varejo Fácil com mais de uma loja
(o alerta vale para qualquer quantidade de dias).

## Relatório Excel

Layout corporativo Alchymist Group: logo no cabeçalho (sem marca d'água), paleta azul-marinho, vinho, dourado e creme, rodapé de impressão com página X de Y. O logo e a paleta ficam em `conciliador/assets` e `conciliador/estilo.py`; para trocar o logo, rode `python tools/gerar_assets.py caminho/do/logo.png`.


No `Resumo`, o bloco **Parâmetros usados nesta conciliação** lista as tolerâncias, a janela de dias de pagamento, os padrões de
reconhecimento do extrato e a origem da configuração (padrão ou o arquivo `config.json` usado), para que o resultado seja
reproduzível. Na aba `Qualidade dos dados` entram também as **linhas ilegíveis** dos arquivos de entrada (valor ou data
impossível de ler): elas são ignoradas **com registro** (arquivo, linha e motivo), geram um alerta no Resumo e **não** entram na
conciliação, nunca são descartadas em silêncio. Na aba `Divergências`, o "valor em aberto" é sempre o valor positivo envolvido.

`Resumo` · `Vendas por dia` (VF × Safra × banco) · `Pagamentos Safra x Banco` · `Extrato` · `Divergências` ·
`Transações Safra` · `Qualidade dos dados`.

## Arquivo de pendências (mais de um dia)

Quando o período tem mais de um dia (de venda ou de pagamento) e algo não fechou, além do relatório o programa gera
`Resultados\Pendencias_<opção>_<data>.xlsx`, só com o que **não foi conciliado**, para achar o furo:
`Resumo` · `Por dia de venda` (Varejo Fácil × Safra × banco, com a etapa onde está o furo) · `Por dia de pagamento` ·
`Vendas não conciliadas` (cada venda do Safra sem pagamento no banco: **FURO** ou *Não verificável* por falta de extrato) ·
`Créditos sem venda`. Se nada ficou pendente, o arquivo não é gerado.

## Ajustes (opcional)

Copie `config.exemplo.json` para `config.json` (na mesma pasta, `Documentos\Conciliador`) e altere só o que precisar — por exemplo quais formatos do
Varejo Fácil entram em cada modalidade (AMEX, Diners e Hipercard ficam **fora** por padrão: não passam pelo Safra) ou
o texto que identifica cada tipo de crédito no extrato. O `config.exemplo.json` traz exatamente os padrões do programa. Valores
inválidos no `config.json` (fora da faixa, regex inseguro, chave desconhecida) não derrubam o programa: a chave volta ao padrão e
o motivo aparece como aviso na abertura e no relatório.

## Desenvolvimento

```
pip install -r requirements-dev.txt
python -m pytest -q tests
python run_conciliador.py
build_exe.bat          # gera dist\conciliador.exe (Windows)
```
O GitHub Actions (`.github/workflows/build-windows.yml`) também gera o `.exe`, roda um teste de fumaça com ele e publica
o artefato `conciliador-windows`.

## PRs, labels e releases (automático)

- **Todo PR para a `main`** precisa de **responsável** (se faltar, o GitHub Actions atribui ao dono do repositório) e de **uma label de tipo**:

  | Label | Quando usar | Próxima versão |
  |---|---|---|
  | `feature` | funcionalidade nova | minor (1.0.1 → 1.1.0) |
  | `fix` | correção de erro | patch (1.0.1 → 1.0.2) |
  | `docs` | só documentação | patch |
  | `chore` | build, infraestrutura, manutenção | patch |
  | `breaking` | muda algo de forma incompatível | major (1.0.1 → 2.0.0) |

  A verificação "PR válido (responsável e label)" falha sem a label. Para **bloquear o merge** sem ela, ative em
  *Settings → Branches → Add rule* (`main`) → *Require status checks to pass* → `PR válido (responsável e label)`.
- **Cada PR mergeado na `main`** publica sozinho uma **Release** (`release.yml`): calcula a versão pela label, roda os testes,
  gera e testa o `conciliador.exe` no Windows, carimba a versão no executável e anexa à Release o `conciliador.exe` e um `.zip`.
  Baixe na aba **Releases** do repositório. Push direto na `main` (sem PR) não gera release.
