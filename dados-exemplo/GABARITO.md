# Gabarito dos dados de exemplo (sintéticos)

Conjunto criado para testar a ferramenta antes da chegada dos dados reais:
13 XML de NFS-e em 3 layouts (ABRASF com namespace, municipal com
`<Situacao>` e layout "achatado" estilo São Paulo) + escrituração em CSV.
Competência: novembro/2026. Prestador: Tecnova Serviços Digitais Ltda.

Rodar com: `python3 conferir.py dados-exemplo saida-exemplo`

## Divergências plantadas (12 — uma de cada tipo)

| Nota | Tipo esperado | O que foi plantado |
|---|---|---|
| 2 | Data do lançamento diferente da emissão | emissão 06/11, lançamento 07/11 |
| 3 | Nota emitida não lançada | nota de R$ 3.200,00 fora do CSV |
| 4 | Valor divergente | nota R$ 2.000,00, lançado R$ 1.900,00 |
| 5 | Nota lançada mais de uma vez | duas linhas idênticas no CSV |
| 6 | Nota cancelada lançada | bloco `NfseCancelamento` no XML, lançada mesmo assim |
| 8 | Cliente divergente | nome e CNPJ de outra empresa no lançamento |
| 9 | Data do lançamento fora da competência | emissão 20/11, lançamento 02/12 |
| 10 | Nota fora da competência lançada | emissão 28/10, lançada em novembro |
| 11 | Nota de outro prestador | prestador "Outra Empresa de TI Ltda" |
| 12 | Diferença de arredondamento (1 centavo) | nota R$ 999,99, lançado R$ 1.000,00 |
| 13 | Documento do cliente inválido | CNPJ do tomador com dígito verificador errado |
| 99 | Lançamento sem nota correspondente | lançamento sem XML |

## O que NÃO deve virar divergência (armadilhas de formatação)

- **Nota 1**: valor `1234.56` no XML × `1.234,56` no CSV; CNPJ com máscara
  no CSV e sem máscara no XML; nome "Padaria Pão Dourado Ltda." ×
  "PADARIA PAO DOURADO" (acento, caixa e sufixo); data ISO no CSV ×
  data/hora no XML.
- **Nota 2**: número `0002` no XML × `2` no CSV; CNPJ começando com zero
  no XML × sem o zero inicial no CSV (planilha "comeu" o zero).
- **Nota 7**: cancelada (via `<Situacao>Cancelada</Situacao>`) e **não**
  lançada — situação correta, nenhuma divergência.

## Totais esperados (etapa extra)

- Total emitido válido (na competência, sem canceladas): **R$ 14.064,55**
- Total escriturado: **R$ 16.594,56**
- Diferença (escriturado − emitido): **R$ 2.530,01**, composta por:
  + R$ 1.230,00 lançamento sem nota · + R$ 1.500,00 duplicidade ·
  + R$ 700,00 cancelada lançada · + R$ 1.800,00 nota de outubro ·
  + R$ 600,00 outro prestador · − R$ 99,99 diferenças de valor
  (− R$ 100,00 da nota 4 e + R$ 0,01 da nota 12) ·
  − R$ 3.200,00 nota 3 não lançada.
