#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
conferencia-independente.py - segunda checagem, por caminho independente.

Objetivo: confirmar os numeros principais do conferir.py sem reutilizar
nenhuma funcao dele. Se os dois caminhos chegam aos mesmos totais, um erro
de leitura ou de soma em um deles apareceria como diferenca aqui.

Como este caminho e diferente do principal:
  - os XML sao lidos como TEXTO, com expressoes regulares simples sobre as
    tags Numero, ValorServicos e o bloco de cancelamento (o conferir.py
    usa o parser XML da biblioteca padrao e busca tags por nome local);
  - os valores sao somados com Decimal a partir do texto original (o
    conferir.py converte tudo para centavos inteiros);
  - o CSV e lido pelas colunas Documento e Valor do cabecalho, sem a
    deteccao flexivel de colunas do conferir.py.

O que e conferido: numero de XML, numero de canceladas, soma emitida sem
as canceladas, soma emitida valida (sem canceladas, na competencia mais
frequente e do prestador mais frequente, que e a definicao do total
emitido do resumo), numero de linhas e soma da escrituracao e quantas
notas casam por numero entre XML e CSV. No fim, esses numeros sao
comparados com o resumo.txt gerado pelo conferir.py, quando ele e
informado ou encontrado no caminho padrao.

Uso:
    python3 conferencia-independente.py [pasta_dados] [resumo.txt]

Padroes: pasta_dados = dados/Teste_Pratico_Dados (ao lado deste script)
e resumo = saida/resumo.txt. Para os dados de exemplo:
    python3 conferencia-independente.py dados-exemplo saida-exemplo/resumo.txt

Somente biblioteca padrao do Python. Nenhuma dependencia externa.
Codigo de saida: 0 se tudo bate (ou se nao ha resumo para comparar),
1 se algum numero comparado diverge.
"""

import csv
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path


def numero_normalizado(texto):
    """Numero da nota sem zeros a esquerda: '000001201' -> '1201'."""
    limpo = re.sub(r"[^A-Za-z0-9]", "", str(texto or "")).upper()
    return limpo.lstrip("0") or limpo


def valor_br_para_decimal(texto):
    """'1.234,56' -> Decimal('1234.56'); '1234.56' -> Decimal('1234.56')."""
    limpo = str(texto or "").strip().replace("R$", "").replace(" ", "")
    if not limpo:
        return None
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    return Decimal(limpo)


def formatar_br(valor):
    """Decimal('143370.00') -> '143.370,00'."""
    texto = f"{valor:,.2f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


# Tags procuradas no texto do XML, tolerando prefixo de namespace
# (ex.: <ns:Numero>1201</ns:Numero>).
_RE_NUMERO = re.compile(
    r"<(?:[\w.-]+:)?(?:NumeroNfse|NumeroNota|NumeroNFe|Numero)>([^<]+)</", re.I)
_RE_VALOR = re.compile(
    r"<(?:[\w.-]+:)?(?:ValorServicos|ValorServico|ValorTotalServicos|"
    r"ValorLiquido|ValorTotal)>([^<]+)</", re.I)
_RE_BLOCO_CANCELAMENTO = re.compile(
    r"<(?:[\w.-]+:)?(?:NfseCancelamento|Cancelamento)>(.*?)</"
    r"(?:[\w.-]+:)?(?:NfseCancelamento|Cancelamento)>", re.I | re.S)
_RE_CANCELADA_FLAG = re.compile(
    r"<(?:[\w.-]+:)?Cancelada>([^<]+)</", re.I)
_RE_SITUACAO = re.compile(
    r"<(?:[\w.-]+:)?(?:Situacao|Status)>([^<]+)</", re.I)
_RE_DATA_EMISSAO = re.compile(
    r"<(?:[\w.-]+:)?DataEmissao(?:Nfse|NFe)?>(\d{4})-(\d{2})", re.I)
_RE_DOC_PRESTADOR_ACHATADO = re.compile(
    r"<(?:[\w.-]+:)?CpfCnpjPrestador>([^<]+)</", re.I)
_RE_BLOCO_PRESTADOR = re.compile(
    r"<(?:[\w.-]+:)?Prestador(?:Servico)?>(.*?)</(?:[\w.-]+:)?"
    r"Prestador(?:Servico)?>", re.I | re.S)
_RE_CNPJ = re.compile(r"<(?:[\w.-]+:)?Cnpj>([^<]+)</", re.I)


def documento_prestador(texto_xml):
    """Documento do prestador, nos layouts com bloco e no achatado."""
    achatado = _RE_DOC_PRESTADOR_ACHATADO.search(texto_xml)
    if achatado:
        return re.sub(r"\D", "", achatado.group(1)).lstrip("0")
    bloco = _RE_BLOCO_PRESTADOR.search(texto_xml)
    if bloco:
        cnpj = _RE_CNPJ.search(bloco.group(1))
        if cnpj:
            return re.sub(r"\D", "", cnpj.group(1)).lstrip("0")
    return ""


def nota_cancelada(texto_xml):
    """Cancelada se ha bloco de cancelamento com conteudo, flag ligada
    ou situacao contendo 'cancelad'. Bloco vazio nao conta."""
    bloco = _RE_BLOCO_CANCELAMENTO.search(texto_xml)
    if bloco and re.sub(r"<[^>]+>", "", bloco.group(1)).strip():
        return True
    flag = _RE_CANCELADA_FLAG.search(texto_xml)
    if flag and flag.group(1).strip().lower() in ("true", "sim", "1", "s"):
        return True
    situacao = _RE_SITUACAO.search(texto_xml)
    return bool(situacao and "cancelad" in situacao.group(1).lower())


def ler_xml_como_texto(pasta_xml):
    """Le cada XML como texto e extrai numero, valor e cancelamento."""
    arquivos = sorted(pasta_xml.glob("*.xml")) + sorted(pasta_xml.glob("*.XML"))
    notas = []
    for arquivo in arquivos:
        texto = arquivo.read_text(encoding="utf-8-sig", errors="replace")
        numero = _RE_NUMERO.search(texto)
        valor = _RE_VALOR.search(texto)
        data = _RE_DATA_EMISSAO.search(texto)
        notas.append({
            "arquivo": arquivo.name,
            "numero": numero_normalizado(numero.group(1)) if numero else "",
            "valor": valor_br_para_decimal(valor.group(1)) if valor else None,
            "cancelada": nota_cancelada(texto),
            "competencia": (data.group(1), data.group(2)) if data else None,
            "prestador": documento_prestador(texto),
        })
    return notas


def ler_csv_simples(caminho_csv):
    """Le o CSV pelas colunas Documento (numero) e Valor do cabecalho."""
    with open(caminho_csv, newline="", encoding="utf-8-sig") as arquivo:
        linhas = [l for l in arquivo if l.strip()]
    separador = ";" if linhas[0].count(";") >= linhas[0].count(",") else ","
    leitor = csv.reader(linhas, delimiter=separador)
    cabecalho = [c.strip().lower() for c in next(leitor)]
    indice_numero = next(
        (i for i, c in enumerate(cabecalho)
         if c in ("documento", "numero", "nota", "nfs-e", "nfse")), None)
    indice_valor = next(
        (i for i, c in enumerate(cabecalho) if "valor" in c), None)
    if indice_numero is None or indice_valor is None:
        raise SystemExit(
            f"Colunas Documento/Valor nao encontradas em {caminho_csv}: "
            f"{cabecalho}")
    lancamentos = []
    for registro in leitor:
        if not any(c.strip() for c in registro):
            continue
        lancamentos.append({
            "numero": numero_normalizado(registro[indice_numero]),
            "valor": valor_br_para_decimal(registro[indice_valor]),
        })
    return lancamentos


def extrair_do_resumo(texto_resumo):
    """Pega os numeros principais do resumo.txt do conferir.py."""
    def inteiro(padrao):
        achado = re.search(padrao, texto_resumo)
        return int(achado.group(1)) if achado else None

    def moeda(padrao):
        achado = re.search(padrao, texto_resumo)
        return valor_br_para_decimal(achado.group(1)) if achado else None

    return {
        "xml": inteiro(r"Notas lidas dos XML:\s*(\d+)"),
        "canceladas": inteiro(r"Notas lidas dos XML:\s*\d+\s*\((\d+)"),
        "lancamentos": inteiro(r"Lançamentos na escrituração:\s*(\d+)"),
        "emitido": moeda(r"Total emitido[^:]*:\s*R\$\s*(-?[\d.,]+)"),
        "escriturado": moeda(r"Total escriturado[^:]*:\s*R\$\s*(-?[\d.,]+)"),
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    base = Path(__file__).resolve().parent
    pasta_dados = Path(argv[0]) if argv else base / "dados" / "Teste_Pratico_Dados"
    caminho_resumo = Path(argv[1]) if len(argv) > 1 else base / "saida" / "resumo.txt"

    pasta_xml = pasta_dados / "xml"
    if not pasta_xml.is_dir():
        pasta_xml = pasta_dados
    csvs = sorted(pasta_dados.glob("*.csv"))
    if not csvs:
        raise SystemExit(f"Nenhum CSV encontrado em {pasta_dados}")
    caminho_csv = next(
        (c for c in csvs if "escritura" in c.name.lower()), csvs[0])

    notas = ler_xml_como_texto(pasta_xml)
    lancamentos = ler_csv_simples(caminho_csv)

    canceladas = [n for n in notas if n["cancelada"]]
    soma_todas = sum((n["valor"] or Decimal("0")) for n in notas)
    soma_canceladas = sum((n["valor"] or Decimal("0")) for n in canceladas)
    soma_emitida = soma_todas - soma_canceladas
    # Soma valida comparavel ao total emitido do resumo: sem canceladas,
    # na competencia mais frequente e do prestador mais frequente.
    competencias = Counter(n["competencia"] for n in notas if n["competencia"])
    prestadores = Counter(n["prestador"] for n in notas if n["prestador"])
    competencia_modal = competencias.most_common(1)[0][0] if competencias else None
    prestador_modal = prestadores.most_common(1)[0][0] if prestadores else ""
    validas = [n for n in notas if not n["cancelada"]
               and n["competencia"] == competencia_modal
               and (not prestador_modal or n["prestador"] == prestador_modal)]
    soma_valida = sum((n["valor"] or Decimal("0")) for n in validas)
    soma_escriturada = sum((l["valor"] or Decimal("0")) for l in lancamentos)

    numeros_xml = {n["numero"] for n in notas if n["numero"]}
    numeros_csv = [l["numero"] for l in lancamentos]
    notas_casadas = numeros_xml & set(numeros_csv)
    lancamentos_casados = sum(1 for n in numeros_csv if n in numeros_xml)

    print("CONFERENCIA INDEPENDENTE (caminho proprio, sem reusar conferir.py)")
    print(f"Pasta de dados: {pasta_dados}")
    print(f"CSV lido: {caminho_csv.name}")
    print()
    print(f"Arquivos XML lidos: {len(notas)}")
    print(f"Notas canceladas: {len(canceladas)}"
          + (f" ({', '.join(n['numero'] for n in canceladas)})"
             if canceladas else ""))
    print(f"Soma de todas as notas: R$ {formatar_br(soma_todas)}")
    print(f"Soma das canceladas: R$ {formatar_br(soma_canceladas)}")
    print(f"Soma emitida sem as canceladas: R$ {formatar_br(soma_emitida)}")
    competencia_txt = (f"{competencia_modal[1]}/{competencia_modal[0]}"
                       if competencia_modal else "nao identificada")
    print(f"Soma emitida valida (sem canceladas, competencia "
          f"{competencia_txt}, prestador mais frequente): "
          f"R$ {formatar_br(soma_valida)}")
    if soma_valida != soma_emitida:
        print(f"  diferenca para a soma sem canceladas: "
              f"R$ {formatar_br(soma_emitida - soma_valida)} de notas fora "
              f"da competencia ou de outro prestador")
    print(f"Linhas da escrituracao: {len(lancamentos)}")
    print(f"Soma escriturada: R$ {formatar_br(soma_escriturada)}")
    print(f"Diferenca (escriturada - emitida sem canceladas): "
          f"R$ {formatar_br(soma_escriturada - soma_emitida)}")
    print(f"Notas casadas por numero (numeros distintos do XML presentes "
          f"no CSV): {len(notas_casadas)} de {len(numeros_xml)}")
    print(f"Lancamentos cujo numero existe no XML: "
          f"{lancamentos_casados} de {len(lancamentos)}")
    print(f"Notas do XML sem lancamento: {len(numeros_xml - set(numeros_csv))}")
    print(f"Lancamentos sem nota no XML: "
          f"{len(lancamentos) - lancamentos_casados}")

    if not caminho_resumo.is_file():
        print()
        print(f"Resumo para comparar nao encontrado: {caminho_resumo}")
        return 0

    resumo = extrair_do_resumo(
        caminho_resumo.read_text(encoding="utf-8", errors="replace"))
    comparacoes = [
        ("numero de XML", len(notas), resumo["xml"]),
        ("numero de canceladas", len(canceladas), resumo["canceladas"]),
        ("linhas da escrituracao", len(lancamentos), resumo["lancamentos"]),
        ("soma emitida valida x total emitido do resumo",
         soma_valida, resumo["emitido"]),
        ("soma escriturada x total escriturado do resumo",
         soma_escriturada, resumo["escriturado"]),
    ]
    print()
    print(f"Comparacao com {caminho_resumo}:")
    divergiu = False
    for rotulo, meu, dele in comparacoes:
        if dele is None:
            print(f"  - {rotulo}: nao encontrado no resumo (meu valor: {meu})")
            continue
        bate = meu == dele
        divergiu = divergiu or not bate
        print(f"  - {rotulo}: {'BATE' if bate else 'NAO BATE'} "
              f"(independente: {meu} | resumo: {dele})")
    if divergiu:
        print("Atencao: numero divergente entre os dois caminhos. "
              "Investigar antes de concluir erro de um dos lados.")
    return 1 if divergiu else 0


if __name__ == "__main__":
    sys.exit(main())
