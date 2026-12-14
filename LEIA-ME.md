# Conciliador de Vendas — Varejo Fácil × Safra × Banco

Programa de linha de comando (cmd) para Windows. Cruza, por dia:

1. **Relatório de Vendas** (Varejo Fácil — "Resumo de Vendas", por formato de pagamento)
2. **Recebimento de Cartões / Pix** (Safra — CSV, layout simples ou completo com `NumeroConta`/gravame)
3. **Extrato bancário** (PDF do ASA já validado; também lê OFX e CSV/XLSX)

e responde: *a venda foi feita? a operadora processou? o banco recebeu o valor correto?*

## Como usar

1. Dê dois cliques em `conciliador.exe` (ou abra o cmd e rode `conciliador`).
2. Escolha **1 Crédito, 2 Débito, 3 Pix ou 4 Todas**.
3. **Arraste os arquivos** para a janela do cmd e aperte ENTER. Pode arrastar um por vez ou os três juntos;
   o programa reconhece cada um pelo conteúdo (a ordem não importa). Para **Pix** (ou "Todas") arraste também o
   extrato do banco que recebe o Pix — vários extratos são aceitos.
4. Com os 3 tipos carregados, ENTER para processar. O relatório sai em `Resultados\Conciliacao_<opção>_<data>.xlsx`
   (ao lado do programa) e um resumo aparece na tela.

Também funciona sem menu:
```
conciliador --opcao debito vendas.xls recebimentos.csv extrato.pdf
```

## Como o cruzamento funciona

| Etapa | Chave | Resultado |
|---|---|---|
| Varejo Fácil × Safra | **dia da venda** + modalidade (soma dos formatos de pagamento) | OK / DIVERGENTE / SÓ NO VAREJO FÁCIL / SÓ NA OPERADORA |
| Safra × Banco (cartões) | **data de pagamento × bandeira × tipo** (débito pré-pago separado) = 1 lançamento no extrato | OK / PAGO EM OUTRA DATA / VALOR DIVERGENTE / NÃO LOCALIZADO NO BANCO |
| Banco × Safra | lançamentos de crédito do extrato que ninguém explica | SEM REGISTRO NA OPERADORA |
| Pix | cada Pix (valor líquido ou bruto) **ou** o total do dia — o programa descobre qual é o formato do extrato | idem |

Tolerância de arredondamento: R$ 0,05 por lote (ou R$ 0,01 por transação do lote).

Outros avisos que o programa dá: linhas duplicadas no CSV do Safra (removidas), NSU do Pix corrompido pelo Excel
(`8,69966E+11`), recebimento **zerado** no Safra (possível gravame/cessão), Safra pagando em conta cujo extrato não foi
enviado, vendas de dias fora do período de algum relatório, e relatório do Varejo Fácil com mais de uma loja.

## Relatório Excel

`Resumo` · `Vendas por dia` (VF × Safra × banco) · `Pagamentos Safra x Banco` · `Extrato` · `Divergências` ·
`Transações Safra` · `Qualidade dos dados`.

## Arquivo de pendências (mais de um dia)

Quando o período tem mais de um dia (de venda ou de pagamento) e algo não fechou, além do relatório o programa gera
`Resultados\Pendencias_<opção>_<data>.xlsx`, só com o que **não foi conciliado**, para achar o furo:
`Resumo` · `Por dia de venda` (Varejo Fácil × Safra × banco, com a etapa onde está o furo) · `Por dia de pagamento` ·
`Vendas não conciliadas` (cada venda do Safra sem pagamento no banco: **FURO** ou *Não verificável* por falta de extrato) ·
`Créditos sem venda`. Se nada ficou pendente, o arquivo não é gerado.

## Ajustes (opcional)

Copie `config.exemplo.json` para `config.json` ao lado do `.exe` e altere só o que precisar — por exemplo quais formatos do
Varejo Fácil entram em cada modalidade (AMEX, Diners e Hipercard ficam **fora** por padrão: não passam pelo Safra) ou
o texto que identifica cada tipo de crédito no extrato.

## Desenvolvimento

```
pip install -r requirements-dev.txt
python -m pytest -q tests
python run_conciliador.py
build_exe.bat          # gera dist\conciliador.exe (Windows)
```
O GitHub Actions (`.github/workflows/build-windows.yml`) também gera o `.exe`, roda um teste de fumaça com ele e publica
o artefato `conciliador-windows`.

## Publicar uma nova versão (Release)

```
git tag v1.0.1
git push origin v1.0.1
```
O GitHub Actions gera o `.exe`, testa e cria a Release "Conciliador v1.0.1" com o `.zip` e o `conciliador.exe`
(aba **Releases** do repositório). Sem expiração, ao contrário dos artefatos do Actions.
