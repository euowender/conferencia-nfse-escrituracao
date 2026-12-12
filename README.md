# Conferência de NFS-e × Escrituração de Receitas

Ferramenta que confere as notas fiscais de serviço emitidas no mês (arquivos
XML) contra os lançamentos de receita da escrituração contábil (CSV) e aponta
todas as divergências entre os dois lados.

Desafio prático da Etapa 2 do processo seletivo da PartWork (Assistente de
Desenvolvimento, Automação e IA). Cliente fictício: Tecnova Serviços Digitais
Ltda, competência de novembro de 2026. Uso de IA permitido pelo enunciado.

## Como executar

Requer apenas Python 3 (biblioteca padrão, nenhuma dependência externa).

Os arquivos originais do desafio não estão neste repositório. Para rodar
nos dados do desafio, coloque a pasta recebida (a que contém `xml/` e o CSV
da escrituração) em `dados/Teste_Pratico_Dados/` e execute:

```bash
python3 conferir.py dados/Teste_Pratico_Dados saida
```

O primeiro argumento é a pasta que contém `xml/` e o CSV da escrituração. O
segundo é a pasta onde os resultados serão gerados. Sem argumentos, a
ferramenta usa `dados/` e `saida/`. O resultado já gerado nos dados do
desafio está em `saida/`, para conferência sem precisar dos arquivos.

Para rodar com o conjunto de exemplo (dados sintéticos com gabarito):

```bash
python3 conferir.py dados-exemplo saida-exemplo
```

Para rodar os testes automatizados:

```bash
python3 -m unittest discover -s tests
```

Para a conferência independente (segundo caminho, sem reusar o código da
ferramenta principal):

```bash
python3 conferencia-independente.py dados/Teste_Pratico_Dados
```

## O que a ferramenta gera

Na pasta de saída:

- `divergencias.csv`: a lista de divergências, com número da nota, tipo,
  detalhe explicando o problema e os dois valores comparados (valor da nota e
  valor lançado), em formato brasileiro e separador ponto e vírgula, pronto
  para abrir em planilha.
- `resumo.txt`: contagens, divergências por tipo e os totais da etapa extra,
  com a explicação da diferença decomposta linha a linha.
- `relatorio.html`: o mesmo resultado em página única para leitura da equipe
  contábil, com severidade, ação sugerida por apontamento e os totais.
  Abre em qualquer navegador, sem internet, e imprime bem.

## Resultado nos dados do desafio

30 XML lidos (1 nota cancelada) e 29 lançamentos na escrituração.
**10 divergências encontradas:**

| Nota | Tipo | Detalhe |
|---|---|---|
| 1205 | Nota emitida não lançada | R$ 1.960,00, Épsilon Educação Corporativa Ltda |
| 1209 | Valor divergente | nota R$ 4.850,00, lançado R$ 4.580,00 |
| 1211 | Nota lançada mais de uma vez | lançada 2 vezes, R$ 2.200,00 cada |
| 1214 | Nota emitida não lançada | R$ 1.780,00, Zeta Imobiliária e Administração Ltda |
| 1216 | Cliente divergente | documento da nota diferente do documento lançado |
| 1218 | Valor divergente | nota R$ 12.300,00, lançado R$ 1.230,00 |
| 1222 | Nota cancelada lançada | cancelada no XML, lançada por R$ 2.890,00 |
| 1225 | Valor divergente | nota R$ 7.940,00, lançado R$ 7.490,00 |
| 1227 | Nota emitida não lançada | R$ 6.330,00, Clínica Gama Saúde Ocupacional Ltda |
| 1231 | Lançamento sem nota correspondente | lançado R$ 2.750,00, não há XML com esse número |

### Etapa extra: os totais do mês

- **Total emitido** (notas válidas da competência, sem as canceladas):
  **R$ 143.370,00**
- **Total escriturado** (soma de todos os lançamentos): **R$ 129.350,00**
- **Diferença** (escriturado − emitido): **−R$ 14.020,00**

De onde vem a diferença, componente a componente:

| Componente | Valor |
|---|---|
| Lançamentos sem nota correspondente | + R$ 2.750,00 |
| Lançamentos duplicados (excedentes) | + R$ 2.200,00 |
| Notas canceladas lançadas | + R$ 2.890,00 |
| Diferenças de valor nos lançamentos casados | − R$ 11.790,00 |
| Notas válidas não lançadas | − R$ 10.070,00 |
| **Diferença total** | **− R$ 14.020,00** |

A soma dos componentes fecha exatamente com a diferença. Se um dia não
fechar, o resíduo aparece no resumo em vez de sumir.

## Decisões tomadas e porquês

1. **O XML é a fonte oficial.** Quando nota e lançamento discordam, a
   divergência é descrita tomando a nota como referência, como pede o
   enunciado.
2. **Diferença só de formatação não é divergência.** Antes de comparar, os
   dois lados são normalizados: CNPJ e CPF comparados só pelos dígitos (com
   ou sem máscara, com ou sem zeros à esquerda), nome do cliente sem acento,
   sem diferença de caixa e sem espaços extras, valor convertido para
   centavos inteiros (o CSV traz `1.234,56` e o XML traz `1234.56`), datas
   aceitas em `dd/mm/aaaa` e `aaaa-mm-dd` com ou sem hora, número da nota sem
   zeros à esquerda.
3. **Valores em centavos inteiros.** Comparar dinheiro em número decimal de
   ponto flutuante gera erro de arredondamento; em centavos, a comparação é
   exata e a decomposição da diferença fecha ao centavo.
4. **Leitura tolerante dos arquivos.** Os XML são lidos ignorando namespace e
   procurando as tags pelo nome, porque cada município tem variação do padrão
   NFS-e. As colunas do CSV são identificadas pelo cabeçalho (Documento, Data
   lançamento, CNPJ cliente, Cliente, Valor), aceitando nomes prováveis
   alternativos, com ou sem BOM e em UTF-8 ou Latin-1. O cancelamento é
   detectado pelo bloco de cancelamento dentro do próprio XML.
5. **Tipos de divergência além da lista do enunciado.** A ferramenta também
   sabe apontar data fora da competência, nota de outro prestador e documento
   inválido. Nos dados do desafio, nenhum desses três apareceu. Uma observação
   honesta: os documentos da base não passam na validação de dígitos
   verificadores de CPF/CNPJ, o que indica documentos fictícios. Por isso,
   documento inválido não foi apontado nota a nota (seria ruído), mas a
   divergência de documento entre nota e lançamento continua sendo apontada.
6. **Nota cancelada e não lançada está correta** e não gera divergência.
7. **Cuidado com os arquivos de saída.** O CSV de resultado protege contra
   injeção de fórmula em planilha e o relatório HTML escapa todo texto vindo
   dos arquivos de entrada. Documento de cliente sai mascarado em todas as
   saídas (só os 2 primeiros e os 2 últimos dígitos, por exemplo
   `90••••••••••27`): a comparação interna usa o documento completo, mas
   relatório que circula por e-mail não precisa levar CPF/CNPJ inteiro
   junto. A ferramenta só lê os originais e escreve na pasta de saída, sem
   enviar dado para fora da máquina.
8. **XML perigoso ou ilegível não derruba a conferência.** Arquivo com
   declaração DOCTYPE/ENTITY é recusado antes da leitura (entidade interna
   pode expandir um arquivo pequeno em gigabytes na memória, o chamado
   billion laughs, e NFS-e legítima não usa DOCTYPE), assim como arquivo
   acima de 5 MB ou ilegível. Cada um vira uma divergência registrada
   ("XML inválido ou incompleto") e a conferência segue com os demais.

## Como conferi o resultado

Três caminhos. Primeiro, um conjunto de dados de exemplo com gabarito
conhecido (`dados-exemplo/GABARITO.md`): 13 notas e uma escrituração com 12
divergências plantadas, uma de cada tipo, mais armadilhas de formatação que
não são erro. A ferramenta encontrou as 12 e não apontou as formatações.
Segundo, 36 testes automatizados cobrindo normalizações, leitura dos XML,
identificação das colunas e cada regra de divergência, todos verdes.
Terceiro, uma conferência independente (`conferencia-independente.py`), um
script separado que lê os XML como texto, soma com Decimal e lê o CSV direto
pelas colunas, sem reaproveitar as funções da ferramenta principal. Nos dados
do desafio, os dois caminhos chegaram aos mesmos números: 30 XML, 1
cancelada, R$ 143.370,00 emitidos, 29 lançamentos e R$ 129.350,00
escriturados.

## Limitações honestas

- O casamento entre nota e lançamento é pelo número da nota. Se um lançamento
  tiver o número digitado errado, ele aparece como lançamento sem nota e a
  nota correspondente aparece como não lançada; a ferramenta não tenta
  adivinhar o par.
- A competência é inferida do mês de emissão mais frequente nos XML.
- A ferramenta confere valor, cliente, documento e presença. Ela não confere
  alíquota de ISS nem retenções, porque a escrituração recebida não traz
  esses campos.
- Layouts de XML muito diferentes do padrão NFS-e podem exigir ajuste nos
  nomes de tag procurados.

## Estrutura do repositório

```
conferir.py                  a ferramenta
conferencia-independente.py  segunda conferência, caminho independente
modelo-relatorio.html        modelo visual do relatório gerado
dados/                       onde colocar os arquivos do desafio (fora do repositório)
dados-exemplo/               dados sintéticos com gabarito conhecido
saida/                       resultado nos dados do desafio
saida-exemplo/               resultado nos dados de exemplo
tests/                       36 testes automatizados
```
