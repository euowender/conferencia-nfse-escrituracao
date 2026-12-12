#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
conferir.py — Conferência de NFS-e (XML) × escrituração de receitas (CSV).

Desafio prático Etapa 2 da PartWork — cliente fictício Tecnova Serviços
Digitais Ltda, competência novembro/2026.

Uso:
    python3 conferir.py [pasta_dados] [pasta_saida]

Padrões: pasta_dados = "dados", pasta_saida = "saida".
A pasta de dados deve conter:
    - subpasta "xml/" com os XML das notas (documento oficial);
    - o CSV da escrituração (separador ";", valores em formato brasileiro).

Saídas geradas na pasta de saída:
    - divergencias.csv  (numero_nota;tipo;detalhe;valor_nota;valor_lancamento)
    - resumo.txt        (contagens, totais e explicação da diferença)
    - relatorio.html    (página simples para leitura/impressão)

Somente biblioteca padrão do Python. Nenhuma dependência externa.

Decisões centrais (o "porquê" de cada uma está comentado ao longo do código):
  1. XML é a fonte oficial. O CSV é conferido contra ele, nunca o contrário.
  2. Diferença só de FORMATAÇÃO não é divergência: valor "1.234,56" no CSV
     e "1234.56" no XML são o mesmo valor; CNPJ com máscara e sem máscara
     são o mesmo documento; nome com acento/caixa diferente é o mesmo nome;
     data em dd/mm/aaaa e em aaaa-mm-dd é a mesma data; número de nota com
     zeros à esquerda é a mesma nota. Para isso, tudo é NORMALIZADO antes
     de comparar (valor vira centavos inteiros, documento vira só dígitos,
     nome perde acento/caixa/pontuação, data vira objeto date, número perde
     os zeros à esquerda).
  3. A leitura do XML é tolerante a namespaces e a variações municipais de
     layout da NFS-e (padrão ABRASF e variantes): comparamos apenas o nome
     local da tag, em caixa baixa e sem separadores.
  4. Competência e prestador "esperado" são inferidos dos próprios XML
     (mês/ano e prestador mais frequentes). Assim a ferramenta não depende
     de valores fixos no código e continua correta se a competência mudar.
"""

import csv
import html
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


# ---------------------------------------------------------------------------
# 1) NORMALIZAÇÕES — as armadilhas de formatação morrem aqui
# ---------------------------------------------------------------------------

def normalizar_texto(texto):
    """Remove acentos, baixa a caixa e colapsa espaços.

    "Tecnova Serviços  Digitais" -> "tecnova servicos digitais".
    Usado para comparar nomes e para reconhecer nomes de coluna/tag.
    """
    if texto is None:
        return ""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


# Sufixos societários que aparecem ora abreviados, ora por extenso, ora
# omitidos na escrituração. Ignorá-los evita falso positivo de "cliente
# divergente" quando só muda o sufixo ("Empresa X Ltda." × "EMPRESA X").
# Um cliente realmente diferente continua sendo detectado pelo nome-base.
_SUFIXOS_SOCIETARIOS = {"ltda", "me", "epp", "eireli", "sa", "ss", "s", "a"}


def normalizar_nome(nome):
    """Normaliza nome de cliente/prestador para comparação.

    Tira acento, caixa, pontuação e sufixo societário no final.
    "AÇO & CIA. LTDA." e "aco e cia" NÃO são igualados de propósito:
    "&" × "e" é troca de palavra, não só formatação. Já "São Paulo
    Serviços Ltda." e "SAO PAULO SERVICOS" são o mesmo nome.
    """
    texto = normalizar_texto(nome)
    texto = re.sub(r"[^a-z0-9 ]", " ", texto)          # pontuação vira espaço
    palavras = texto.split()
    while palavras and palavras[-1] in _SUFIXOS_SOCIETARIOS:
        palavras.pop()
    return " ".join(palavras)


def normalizar_numero_nota(numero):
    """Número da nota sem zeros à esquerda: "000123" -> "123".

    Se o número tiver letras (alguns municípios usam série alfanumérica),
    mantemos letras e dígitos em caixa alta, sem espaços/hífens.
    """
    if numero is None:
        return ""
    texto = str(numero).strip()
    if texto.isdigit():
        return texto.lstrip("0") or "0"
    return re.sub(r"[^A-Za-z0-9]", "", texto).upper().lstrip("0") or texto.upper()


def somente_digitos(texto):
    """Extrai só os dígitos: "12.345.678/0001-90" -> "12345678000190"."""
    if texto is None:
        return ""
    return re.sub(r"\D", "", str(texto))


def chave_documento(documento):
    """Chave de comparação do CPF/CNPJ, ignorando zeros à esquerda.

    Planilhas costumam "comer" o zero inicial do CNPJ. "01234567000189"
    e "1234567000189" (zero perdido) são o mesmo documento.
    """
    return somente_digitos(documento).lstrip("0")


def mascarar_documento(documento):
    """Documento mascarado para exibição: só os 2 primeiros e os 2 últimos.

    "12345678000190" -> "12••••••••••90". A comparação interna continua
    usando o documento completo; a máscara é só para o que sai da
    ferramenta (CSV, resumo e relatório HTML), porque relatório de
    conferência circula por e-mail e conversa, e documento completo de
    cliente não precisa circular junto. Dois dígitos de cada ponta
    bastam para a equipe reconhecer qual documento é e conferir na
    fonte.
    """
    digitos = somente_digitos(documento)
    if len(digitos) <= 4:
        return "•" * len(digitos)
    return digitos[:2] + "•" * (len(digitos) - 4) + digitos[-2:]


def _digito_verificador(digitos, pesos):
    soma = sum(int(d) * p for d, p in zip(digitos, pesos))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def documento_valido(documento):
    """Valida CPF (11 dígitos) ou CNPJ (14) pelos dígitos verificadores.

    Aceita documento que perdeu zeros à esquerda na planilha (10 dígitos
    de CPF ou 12–13 de CNPJ são completados com zeros antes de validar).
    Retorna True/False; documento vazio retorna False.
    """
    digitos = somente_digitos(documento)
    if len(digitos) in (10, 11):
        digitos = digitos.zfill(11)
        if len(set(digitos)) == 1:
            return False
        d1 = _digito_verificador(digitos[:9], range(10, 1, -1))
        d2 = _digito_verificador(digitos[:10], range(11, 1, -1))
        return digitos[9] == str(d1) and digitos[10] == str(d2)
    if len(digitos) in (12, 13, 14):
        digitos = digitos.zfill(14)
        if len(set(digitos)) == 1:
            return False
        d1 = _digito_verificador(digitos[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
        d2 = _digito_verificador(digitos[:13], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
        return digitos[12] == str(d1) and digitos[13] == str(d2)
    return False


def valor_para_centavos(valor):
    """Converte valor monetário para centavos inteiros (int) ou None.

    Aceita os formatos que aparecem na prática:
      - brasileiro: "1.234,56", "R$ 1.234,56", "0,99"
      - XML/decimal com ponto: "1234.56", "1234.5"
      - milhar sem centavos: "1.234" (no CSV brasileiro é mil duzentos
        e trinta e quatro reais, não 1,234)
      - inteiro puro: "1500"
    Trabalhar em centavos inteiros elimina erro de ponto flutuante:
    0.1 + 0.2 != 0.3 em float, mas 10 + 20 == 30 em centavos.
    """
    if valor is None:
        return None
    if isinstance(valor, (int, float, Decimal)):
        texto = str(valor)
    else:
        texto = str(valor).strip().replace("R$", "").replace("\xa0", "").strip()
    if not texto:
        return None
    negativo = texto.startswith("-") or (texto.startswith("(") and texto.endswith(")"))
    texto = texto.strip("()-+ ").replace(" ", "")
    if not re.fullmatch(r"[0-9.,]+", texto):
        return None
    if "," in texto:
        # Vírgula presente => formato brasileiro: ponto é milhar.
        inteiro, _, fracao = texto.rpartition(",")
        inteiro = inteiro.replace(".", "") or "0"
        fracao = (fracao + "00")[:2] if fracao else "00"
        # Terceira casa decimal (ex.: 10,005) arredonda para o centavo.
        if len(texto.rpartition(",")[2]) > 2:
            numero = Decimal(f"{inteiro}.{texto.rpartition(',')[2]}")
            centavos = int((numero * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        else:
            centavos = int(inteiro) * 100 + int(fracao)
    elif "." in texto:
        partes = texto.split(".")
        if len(partes) > 2 or (len(partes[-1]) == 3 and len(partes[0]) <= 3):
            # "1.234" ou "1.234.567": ponto é separador de milhar.
            centavos = int("".join(partes)) * 100
        else:
            # "1234.56": ponto é separador decimal (padrão do XML).
            numero = Decimal(texto)
            centavos = int((numero * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    else:
        centavos = int(texto) * 100
    return -centavos if negativo else centavos


def formatar_valor_br(centavos):
    """Centavos inteiros -> texto brasileiro: 123456 -> "1.234,56"."""
    if centavos is None:
        return ""
    sinal = "-" if centavos < 0 else ""
    reais, cent = divmod(abs(centavos), 100)
    inteiro = f"{reais:,}".replace(",", ".")
    return f"{sinal}{inteiro},{cent:02d}"


_FORMATOS_DATA = (
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y",
)


def parse_data(texto):
    """Converte data em vários formatos para datetime.date, ou None.

    Aceita "2026-11-05", "2026-11-05T10:30:00" (XML), "05/11/2026" e
    "05/11/2026 10:30" (CSV). A hora é descartada: a conferência é por dia.
    """
    if texto is None:
        return None
    if isinstance(texto, datetime):
        return texto.date()
    if isinstance(texto, date):
        return texto
    limpo = str(texto).strip()
    if not limpo:
        return None
    # Remove fuso horário no fim (ex.: "2026-11-05T10:30:00-03:00" ou "Z").
    limpo = re.sub(r"([+-]\d{2}:?\d{2}|Z)$", "", limpo)
    for formato in _FORMATOS_DATA:
        try:
            return datetime.strptime(limpo, formato).date()
        except ValueError:
            continue
    return None


def formatar_data(data):
    return data.strftime("%d/%m/%Y") if data else "—"


# ---------------------------------------------------------------------------
# 2) LEITURA DOS XML DAS NOTAS (fonte oficial)
# ---------------------------------------------------------------------------

@dataclass
class Nota:
    """Uma NFS-e lida do XML, já com os campos normalizados."""
    arquivo: str
    numero: str = ""                 # normalizado, sem zeros à esquerda
    numero_original: str = ""
    data_emissao: date = None
    valor_centavos: int = None
    tomador_nome: str = ""
    tomador_documento: str = ""      # só dígitos
    prestador_nome: str = ""
    prestador_documento: str = ""    # só dígitos
    cancelada: bool = False
    erro: str = ""                   # preenchido se o XML for inválido/incompleto


def _tag_local(elemento):
    """Nome da tag sem namespace, caixa baixa, sem separadores.

    "{http://www.abrasf.org.br/nfse.xsd}InfNfse" -> "infnfse".
    É isso que torna a leitura tolerante a namespaces: cada município
    usa o seu, mas o nome local da tag costuma ser o mesmo.
    """
    tag = elemento.tag.rsplit("}", 1)[-1] if isinstance(elemento.tag, str) else ""
    return re.sub(r"[^a-z0-9]", "", tag.lower())


def _texto(elemento):
    return (elemento.text or "").strip() if elemento is not None else ""


def _mapa_pais(raiz):
    return {filho: pai for pai in raiz.iter() for filho in pai}


def _ancestrais(elemento, pais):
    atual = pais.get(elemento)
    while atual is not None:
        yield atual
        atual = pais.get(atual)


def _buscar(raiz, tags_prioritarias, pais, excluir_ancestrais=()):
    """Primeiro elemento cuja tag esteja na lista, respeitando a prioridade.

    A ordem da lista importa: "numeronfse" vale mais que "numero" genérico.
    Elementos dentro de blocos excluídos (ex.: RPS, lote, cancelamento)
    são ignorados para não confundir, por exemplo, o número do RPS com
    o número da nota.
    """
    elementos = list(raiz.iter())
    for tag in tags_prioritarias:
        for elemento in elementos:
            if _tag_local(elemento) != tag or not _texto(elemento):
                continue
            if any(any(trecho in _tag_local(a) for trecho in excluir_ancestrais)
                   for a in _ancestrais(elemento, pais)):
                continue
            return elemento
    return None


# Listas de nomes de tag conhecidos nos layouts de NFS-e (ABRASF e variantes
# municipais). A busca é por nome exato normalizado, nunca por "contém",
# para não capturar campos vizinhos (ex.: ValorIss não é valor do serviço).
_TAGS_NUMERO = ["numeronfse", "numeronota", "numeronfe", "nnfse", "numero"]
_TAGS_DATA_EMISSAO = ["dataemissaonfse", "dataemissaonfe", "dataemissaonota",
                      "dataemissao", "datahoraemissao",
                      "dtemissao", "dhemissao", "emissao"]
_TAGS_VALOR = ["valorservicos", "valorservico", "valortotalservicos",
               "valortotalservico", "vserv", "valorliquido", "valortotal",
               "valor"]
_TAGS_BLOCO_PRESTADOR = ["prestadorservico", "prestadordeservico",
                         "prestador", "emitente"]
_TAGS_BLOCO_TOMADOR = ["tomadorservico", "tomadordeservico", "tomador",
                       "destinatario", "cliente"]
_TAGS_DOCUMENTO = ["cnpj", "cpf", "cpfcnpj", "documento", "cpfcnpjprestador"]
_TAGS_NOME = ["razaosocial", "nome", "nomefantasia"]


def _extrair_pessoa(raiz, pais, tags_bloco, sufixo):
    """Extrai (nome, documento) do prestador ou do tomador.

    Primeiro procura o bloco da pessoa (ex.: <TomadorServico>) e lê nome e
    documento dentro dele — assim não confundimos o CNPJ do prestador com
    o do tomador. Se o layout for "achatado" (sem bloco, como o da
    Prefeitura de São Paulo: <RazaoSocialTomador>, <CPFCNPJTomador>),
    cai para a busca por tags com o sufixo da pessoa.
    """
    for elemento in raiz.iter():
        if _tag_local(elemento) in tags_bloco:
            bloco_pais = _mapa_pais(elemento)
            nome_el = _buscar(elemento, _TAGS_NOME, bloco_pais)
            doc_el = _buscar(elemento, _TAGS_DOCUMENTO, bloco_pais)
            nome, documento = _texto(nome_el), somente_digitos(_texto(doc_el))
            if nome or documento:
                return nome, documento
    nome_el = _buscar(raiz, [f"razaosocial{sufixo}", f"nome{sufixo}"], pais)
    doc_el = _buscar(raiz, [f"cpfcnpj{sufixo}", f"cnpj{sufixo}", f"cpf{sufixo}"], pais)
    return _texto(nome_el), somente_digitos(_texto(doc_el))


def _detectar_cancelamento(raiz):
    """Detecta nota cancelada pelo bloco/tag de cancelamento no próprio XML.

    Regras:
      - tag contendo "cancel" (Cancelamento, NfseCancelamento,
        DataHoraCancelamento, MotivoCancelamento...) com algum conteúdo
        dentro => cancelada. Tag vazia é só um campo não preenchido do
        layout e NÃO significa cancelamento.
      - <Cancelada>true/sim/1</Cancelada> => cancelada; "false/não/0" não.
      - tag de situação/status com texto contendo "cancelad" => cancelada.
    """
    for elemento in raiz.iter():
        tag = _tag_local(elemento)
        if "cancel" in tag:
            textos = [_texto(e) for e in elemento.iter()]
            conteudo = " ".join(t for t in textos if t).strip()
            if not conteudo:
                continue
            if normalizar_texto(conteudo) in ("false", "nao", "0", "n"):
                continue
            return True
        if tag in ("situacao", "status", "situacaonfse", "statusnfse"):
            if "cancelad" in normalizar_texto(_texto(elemento)):
                return True
    return False


# Teto de tamanho por XML. Uma NFS-e real tem poucos KB; arquivo muito
# maior que isso não é nota, é problema (ou ataque). 5 MB é folga ampla.
LIMITE_TAMANHO_XML_BYTES = 5 * 1024 * 1024


def ler_nota_xml(caminho):
    """Lê um arquivo XML e devolve uma Nota (com .erro se algo faltar).

    Robustez e segurança: arquivo ilegível, gigante ou com DOCTYPE/
    ENTITY não derruba a conferência inteira. Ele vira uma Nota com
    .erro preenchido, que a conferência registra como divergência
    "XML inválido ou incompleto" e segue com os demais arquivos.
    DOCTYPE/ENTITY é recusado porque entidade interna pode expandir
    um arquivo pequeno em gigabytes na memória (billion laughs) e
    entidade externa é o caminho clássico de XXE. NFS-e legítima não
    precisa de nenhum dos dois.
    """
    nota = Nota(arquivo=Path(caminho).name)
    try:
        tamanho = Path(caminho).stat().st_size
    except OSError as exc:
        nota.erro = f"arquivo ilegível ({exc.strerror or exc})"
        return nota
    if tamanho > LIMITE_TAMANHO_XML_BYTES:
        nota.erro = (f"arquivo recusado por tamanho: {tamanho} bytes, "
                     f"acima do limite de {LIMITE_TAMANHO_XML_BYTES} bytes "
                     "por XML")
        return nota
    try:
        conteudo = Path(caminho).read_bytes()
    except OSError as exc:
        nota.erro = f"arquivo ilegível ({exc.strerror or exc})"
        return nota
    # A busca é nos bytes, sem decodificar: DOCTYPE e ENTITY são ASCII
    # em qualquer codificação usada em XML. A recusa é conservadora:
    # até um comentário contendo a palavra derruba o arquivo, o que é
    # preferível a tentar interpretar a declaração.
    maiusculo = conteudo.upper()
    if b"<!DOCTYPE" in maiusculo or b"<!ENTITY" in maiusculo:
        nota.erro = ("XML recusado por segurança: contém declaração "
                     "DOCTYPE/ENTITY, que nota fiscal legítima não usa "
                     "e que pode expandir entidades na memória")
        return nota
    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as exc:
        nota.erro = f"XML malformado ({exc})"
        return nota
    pais = _mapa_pais(raiz)
    # Número/data/valor fora dos blocos de RPS, lote e cancelamento.
    excluir = ("rps", "lote", "cancel")
    numero_el = _buscar(raiz, _TAGS_NUMERO, pais, excluir)
    data_el = _buscar(raiz, _TAGS_DATA_EMISSAO, pais, excluir)
    valor_el = _buscar(raiz, _TAGS_VALOR, pais, excluir)
    nota.numero_original = _texto(numero_el)
    nota.numero = normalizar_numero_nota(nota.numero_original)
    nota.data_emissao = parse_data(_texto(data_el))
    nota.valor_centavos = valor_para_centavos(_texto(valor_el))
    nota.prestador_nome, nota.prestador_documento = _extrair_pessoa(
        raiz, pais, _TAGS_BLOCO_PRESTADOR, "prestador")
    nota.tomador_nome, nota.tomador_documento = _extrair_pessoa(
        raiz, pais, _TAGS_BLOCO_TOMADOR, "tomador")
    nota.cancelada = _detectar_cancelamento(raiz)
    faltando = []
    if not nota.numero:
        faltando.append("número da nota")
    if nota.data_emissao is None:
        faltando.append("data de emissão")
    if nota.valor_centavos is None:
        faltando.append("valor do serviço")
    if faltando:
        nota.erro = "campo(s) não encontrado(s) no XML: " + ", ".join(faltando)
    return nota


def ler_notas(pasta_xml):
    """Lê todos os .xml da pasta, em ordem de nome de arquivo."""
    arquivos = sorted(Path(pasta_xml).glob("*.xml")) + \
        sorted(Path(pasta_xml).glob("*.XML"))
    return [ler_nota_xml(a) for a in arquivos]


# ---------------------------------------------------------------------------
# 3) LEITURA DA ESCRITURAÇÃO (CSV)
# ---------------------------------------------------------------------------

@dataclass
class Lancamento:
    """Uma linha da escrituração, já normalizada."""
    linha: int                       # linha no CSV (para rastrear no Excel)
    numero: str = ""                 # normalizado, sem zeros à esquerda
    numero_original: str = ""
    data: date = None
    cliente_nome: str = ""
    cliente_documento: str = ""      # só dígitos
    valor_centavos: int = None


def _ler_texto_tolerante(caminho):
    """Lê o arquivo tentando utf-8 (com ou sem BOM) e depois latin-1.

    Escrituração exportada de sistema contábil brasileiro frequentemente
    vem em latin-1/Windows-1252; forçar utf-8 quebraria os acentos.
    """
    dados = Path(caminho).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return dados.decode(encoding)
        except UnicodeDecodeError:
            continue
    return dados.decode("latin-1", errors="replace")


def _detectar_colunas(cabecalho):
    """Mapeia cada campo lógico para o índice da coluna no CSV.

    O enunciado não fixa os nomes das colunas, então reconhecemos nomes
    prováveis. Layout real do desafio: Documento (número da nota com
    zeros à esquerda) | Data lançamento | CNPJ cliente | Cliente | Valor |
    Histórico. Outros layouts comuns: Nota/Nº NFS-e, Data, Tomador,
    CNPJ/CPF, Valor do Serviço etc. A comparação é sobre o nome
    normalizado (sem acento/caixa/pontuação): "CNPJ cliente" vira
    "cnpjcliente", "Data lançamento" vira "datalancamento".

    A ordem das regras resolve as ambiguidades:
      - "cnpjcliente" contém "cliente", mas é o documento: CNPJ/CPF vem
        antes de cliente;
      - "documento" sozinho é o número da nota neste layout, mas em
        outros pode ser o CPF/CNPJ: só vira número se nenhuma coluna de
        nota/número existir; se o número já foi achado, "documento"
        vira o documento do cliente;
      - "historico" (texto livre) não casa com regra nenhuma e é ignorado.
    """
    nomes = [re.sub(r"[^a-z0-9]", "", normalizar_texto(c)) for c in cabecalho]
    colunas = {}

    def atribuir(campo, predicado):
        for indice, nome in enumerate(nomes):
            if indice not in colunas.values() and predicado(nome):
                colunas[campo] = indice
                return

    atribuir("valor", lambda n: "valor" in n or n in ("total", "montante"))
    atribuir("documento", lambda n: "cnpj" in n or "cpf" in n)
    atribuir("data", lambda n: "data" in n or "emissao" in n)
    atribuir("numero", lambda n: any(t in n for t in
                                     ("nota", "numero", "nfse", "nfe")))
    atribuir("cliente", lambda n: any(t in n for t in
                                      ("cliente", "tomador", "razaosocial", "nome")))
    # "Documento" residual: número da nota se ainda não achamos o número;
    # senão, documento do cliente se ainda não achamos o documento.
    if "numero" not in colunas:
        atribuir("numero", lambda n: n in ("documento", "doc", "documentofiscal"))
    if "documento" not in colunas:
        atribuir("documento", lambda n: "documento" in n or n == "doc")
    return colunas


def ler_escrituracao(caminho_csv):
    """Lê o CSV da escrituração e devolve (lançamentos, avisos)."""
    texto = _ler_texto_tolerante(caminho_csv)
    linhas = [l for l in texto.splitlines() if l.strip()]
    if not linhas:
        raise ValueError(f"O arquivo de escrituração está vazio: {caminho_csv}")
    # Separador esperado é ";". Se a primeira linha tiver mais vírgulas que
    # ponto e vírgula, aceitamos vírgula (exportação em outro padrão).
    separador = ";" if linhas[0].count(";") >= linhas[0].count(",") else ","
    leitor = csv.reader(linhas, delimiter=separador)
    registros = list(leitor)
    cabecalho, corpo = registros[0], registros[1:]
    colunas = _detectar_colunas(cabecalho)
    faltando = [c for c in ("numero", "valor") if c not in colunas]
    if faltando:
        raise ValueError(
            "Não consegui identificar as colunas de "
            + " e ".join(faltando)
            + f" no CSV. Cabeçalho encontrado: {cabecalho}")
    avisos = []
    for campo in ("data", "cliente", "documento"):
        if campo not in colunas:
            avisos.append(f"Coluna de {campo} não encontrada no CSV; "
                          f"a conferência desse campo foi pulada.")

    def celula(registro, campo):
        indice = colunas.get(campo)
        if indice is None or indice >= len(registro):
            return ""
        return registro[indice].strip()

    lancamentos = []
    for posicao, registro in enumerate(corpo, start=2):  # linha 1 = cabeçalho
        if not any(c.strip() for c in registro):
            continue
        numero_original = celula(registro, "numero")
        lancamentos.append(Lancamento(
            linha=posicao,
            numero=normalizar_numero_nota(numero_original),
            numero_original=numero_original,
            data=parse_data(celula(registro, "data")),
            cliente_nome=celula(registro, "cliente"),
            cliente_documento=somente_digitos(celula(registro, "documento")),
            valor_centavos=valor_para_centavos(celula(registro, "valor")),
        ))
    return lancamentos, avisos


# ---------------------------------------------------------------------------
# 4) CONFERÊNCIA — as regras de divergência
# ---------------------------------------------------------------------------

@dataclass
class Divergencia:
    numero: str
    tipo: str
    detalhe: str
    valor_nota_centavos: int = None
    valor_lancamento_centavos: int = None


@dataclass
class Resultado:
    divergencias: list = field(default_factory=list)
    observacoes: list = field(default_factory=list)
    competencia: tuple = None        # (ano, mês)
    prestador_esperado: str = ""
    total_emitido_centavos: int = 0  # válidas na competência, sem canceladas
    total_escriturado_centavos: int = 0
    # Componentes que explicam (escriturado − emitido), linha a linha.
    explicacao: list = field(default_factory=list)  # [(rótulo, centavos)]


def _inferir_competencia(notas, lancamentos):
    """Competência = mês/ano de emissão mais frequente entre as notas.

    No desafio é novembro/2026. Inferir dos dados (em vez de fixar no
    código) mantém a ferramenta correta se ela for reusada em outro mês.
    Empate: vence o mês mais recente entre os mais frequentes.
    """
    contagem = Counter((n.data_emissao.year, n.data_emissao.month)
                       for n in notas if n.data_emissao)
    if not contagem:
        contagem = Counter((l.data.year, l.data.month)
                           for l in lancamentos if l.data)
    if not contagem:
        return None
    maior = max(contagem.values())
    return max(mes for mes, qtd in contagem.items() if qtd == maior)


def _inferir_prestador(notas):
    """Prestador esperado = documento de prestador mais frequente nos XML.

    A escrituração é de UMA empresa (Tecnova). Nota de outro prestador
    lançada nela é divergência — mas só dá para afirmar isso comparando
    com o prestador predominante do conjunto.
    """
    contagem = Counter(chave_documento(n.prestador_documento)
                       for n in notas if n.prestador_documento)
    return contagem.most_common(1)[0][0] if contagem else ""


def conferir(notas, lancamentos):
    """Aplica todas as regras e devolve um Resultado.

    Ordem do raciocínio:
      a) classifica cada nota (válida / cancelada / fora da competência /
         de outro prestador / duplicada nos XML / inválida);
      b) casa lançamentos com notas pelo número normalizado;
      c) compara valor, cliente e data de cada par casado;
      d) fecha os totais e a explicação da diferença.
    """
    resultado = Resultado()
    div = resultado.divergencias
    resultado.competencia = _inferir_competencia(notas, lancamentos)
    prestador_esperado = _inferir_prestador(notas)
    nome_prestador = next(
        (n.prestador_nome for n in notas
         if chave_documento(n.prestador_documento) == prestador_esperado
         and n.prestador_nome), "")
    resultado.prestador_esperado = nome_prestador or mascarar_documento(prestador_esperado)
    ano, mes = resultado.competencia or (None, None)

    def na_competencia(data):
        return bool(data) and (data.year, data.month) == (ano, mes)

    # --- a) classificação das notas -------------------------------------
    # A primeira ocorrência de cada número é a nota "oficial" para o
    # casamento; XML repetido do mesmo número é divergência própria.
    notas_por_numero = {}
    for nota in notas:
        if nota.erro:
            div.append(Divergencia(
                nota.numero or "—", "XML inválido ou incompleto",
                f"Arquivo {nota.arquivo}: {nota.erro}. "
                "A nota não entrou na conferência nem nos totais.",
                nota.valor_centavos, None))
            continue
        if nota.numero in notas_por_numero:
            div.append(Divergencia(
                nota.numero, "Nota duplicada nos arquivos XML",
                f"O número {nota.numero} aparece em mais de um XML "
                f"({notas_por_numero[nota.numero].arquivo} e {nota.arquivo}). "
                "Vale a primeira ocorrência para a conferência.",
                nota.valor_centavos, None))
            continue
        notas_por_numero[nota.numero] = nota

    def classe(nota):
        """Categoria da nota para regras e totais (nesta ordem de prioridade)."""
        if nota.cancelada:
            return "cancelada"
        if prestador_esperado and nota.prestador_documento and \
                chave_documento(nota.prestador_documento) != prestador_esperado:
            return "outro_prestador"
        if not na_competencia(nota.data_emissao):
            return "fora_competencia"
        return "valida"

    # --- b) casamento lançamento × nota ---------------------------------
    lancamentos_por_numero = defaultdict(list)
    for lanc in lancamentos:
        lancamentos_por_numero[lanc.numero].append(lanc)

    # Heurística da data: se a maioria dos lançamentos casados tem data
    # diferente da emissão, a escrituração provavelmente usa a data do
    # lançamento contábil (convenção legítima), e não a da emissão.
    # Nesse caso não geramos uma divergência por linha — registramos a
    # observação no resumo. Data fora da competência é sempre apontada.
    casados = [(notas_por_numero[l.numero], l) for l in lancamentos
               if l.numero in notas_por_numero and l.data
               and notas_por_numero[l.numero].data_emissao]
    # Só conta como evidência de convenção a data diferente DENTRO da
    # competência; lançamento em outro mês é divergência, não convenção.
    datas_diferentes = sum(1 for n, l in casados
                           if l.data != n.data_emissao and na_competencia(l.data))
    convencao_data_lancamento = bool(casados) and \
        datas_diferentes > len(casados) / 2
    if convencao_data_lancamento:
        resultado.observacoes.append(
            f"Em {datas_diferentes} de {len(casados)} lançamentos casados a "
            "data difere da emissão: a escrituração parece usar a data do "
            "lançamento contábil. Por isso, diferença de dia dentro da "
            "competência não foi apontada como divergência (data fora da "
            "competência continua sendo apontada).")

    # Componentes da explicação da diferença (escriturado − emitido).
    comp = Counter()

    for lanc in lancamentos:
        nota = notas_por_numero.get(lanc.numero)
        valor_lanc = lanc.valor_centavos or 0

        if lanc.valor_centavos is None or lanc.valor_centavos <= 0:
            div.append(Divergencia(
                lanc.numero or "—", "Valor inválido no lançamento",
                f"Linha {lanc.linha} da escrituração com valor "
                f"{'não reconhecido' if lanc.valor_centavos is None else 'zero ou negativo'}.",
                nota.valor_centavos if nota else None, lanc.valor_centavos))

        if nota is None:
            div.append(Divergencia(
                lanc.numero or "—", "Lançamento sem nota correspondente",
                f"Linha {lanc.linha}: nota {lanc.numero_original} lançada "
                f"para {lanc.cliente_nome or 'cliente não informado'} em "
                f"{formatar_data(lanc.data)}, mas não há XML com esse número.",
                None, lanc.valor_centavos))
            comp["Lançamentos sem nota correspondente"] += valor_lanc
            continue

        posicao = lancamentos_por_numero[lanc.numero].index(lanc)
        if posicao > 0:
            # Duplicidade: só o primeiro lançamento "casa" com a nota;
            # os seguintes são receita contada a mais.
            div.append(Divergencia(
                lanc.numero, "Nota lançada mais de uma vez",
                f"A nota {lanc.numero} foi lançada "
                f"{len(lancamentos_por_numero[lanc.numero])} vezes "
                f"(linhas {', '.join(str(x.linha) for x in lancamentos_por_numero[lanc.numero])}). "
                f"Este lançamento (linha {lanc.linha}) é duplicidade.",
                nota.valor_centavos, lanc.valor_centavos))
            comp["Lançamentos duplicados (excedentes)"] += valor_lanc
            continue

        categoria = classe(nota)
        if categoria == "cancelada":
            div.append(Divergencia(
                lanc.numero, "Nota cancelada lançada",
                f"A nota {lanc.numero} consta como CANCELADA no XML "
                f"({nota.arquivo}), mas foi lançada na linha {lanc.linha} "
                "da escrituração. Nota cancelada não é receita.",
                nota.valor_centavos, lanc.valor_centavos))
            comp["Notas canceladas lançadas"] += valor_lanc
            continue
        if categoria == "outro_prestador":
            div.append(Divergencia(
                lanc.numero, "Nota de outro prestador",
                f"O prestador da nota {lanc.numero} é "
                f"{nota.prestador_nome or 'não identificado'} "
                f"({mascarar_documento(nota.prestador_documento)}), diferente do prestador da "
                f"escrituração ({resultado.prestador_esperado}).",
                nota.valor_centavos, lanc.valor_centavos))
            comp["Notas de outro prestador lançadas"] += valor_lanc
            continue
        if categoria == "fora_competencia":
            div.append(Divergencia(
                lanc.numero, "Nota fora da competência lançada",
                f"A nota {lanc.numero} foi emitida em "
                f"{formatar_data(nota.data_emissao)}, fora da competência "
                f"{mes:02d}/{ano}, mas foi lançada nesta escrituração "
                f"(linha {lanc.linha}).",
                nota.valor_centavos, lanc.valor_centavos))
            comp["Notas fora da competência lançadas"] += valor_lanc
            continue

        # --- c) nota válida casada: comparar valor, cliente e data ------
        if lanc.valor_centavos is not None and nota.valor_centavos is not None:
            diferenca = lanc.valor_centavos - nota.valor_centavos
            comp["Diferenças de valor nos lançamentos casados"] += diferenca
            if diferenca != 0:
                if abs(diferenca) == 1:
                    # Um centavo é assinatura clássica de arredondamento
                    # (ex.: valor com 3 casas arredondado na escrituração).
                    tipo = "Diferença de arredondamento (1 centavo)"
                    detalhe = (f"Nota de R$ {formatar_valor_br(nota.valor_centavos)} "
                               f"lançada como R$ {formatar_valor_br(lanc.valor_centavos)}: "
                               "diferença de exatamente 1 centavo, típica de "
                               "arredondamento. Conferir a regra usada.")
                else:
                    tipo = "Valor divergente"
                    detalhe = (f"Nota de R$ {formatar_valor_br(nota.valor_centavos)} "
                               f"lançada como R$ {formatar_valor_br(lanc.valor_centavos)} "
                               f"(diferença de R$ {formatar_valor_br(diferenca)}). "
                               "O XML é o documento oficial.")
                div.append(Divergencia(lanc.numero, tipo, detalhe,
                                       nota.valor_centavos, lanc.valor_centavos))

        problemas_cliente = []
        if nota.tomador_documento and lanc.cliente_documento and \
                chave_documento(nota.tomador_documento) != \
                chave_documento(lanc.cliente_documento):
            problemas_cliente.append(
                f"documento da nota {mascarar_documento(nota.tomador_documento)} × "
                f"documento lançado {mascarar_documento(lanc.cliente_documento)}")
        if nota.tomador_nome and lanc.cliente_nome and \
                normalizar_nome(nota.tomador_nome) != \
                normalizar_nome(lanc.cliente_nome):
            problemas_cliente.append(
                f"cliente da nota \"{nota.tomador_nome}\" × "
                f"cliente lançado \"{lanc.cliente_nome}\"")
        if problemas_cliente:
            div.append(Divergencia(
                lanc.numero, "Cliente divergente",
                "Dados do cliente diferentes entre nota e lançamento: "
                + "; ".join(problemas_cliente) + ".",
                nota.valor_centavos, lanc.valor_centavos))

        if lanc.data and not na_competencia(lanc.data):
            div.append(Divergencia(
                lanc.numero, "Data do lançamento fora da competência",
                f"Nota emitida em {formatar_data(nota.data_emissao)} "
                f"(competência {mes:02d}/{ano}), mas lançada com data "
                f"{formatar_data(lanc.data)}. Receita de {mes:02d}/{ano} "
                "lançada em outro mês distorce a apuração dos dois meses.",
                nota.valor_centavos, lanc.valor_centavos))
        elif lanc.data and nota.data_emissao and lanc.data != nota.data_emissao \
                and not convencao_data_lancamento:
            div.append(Divergencia(
                lanc.numero, "Data do lançamento diferente da emissão",
                f"Nota emitida em {formatar_data(nota.data_emissao)}, "
                f"lançada com data {formatar_data(lanc.data)} "
                "(mesma competência).",
                nota.valor_centavos, lanc.valor_centavos))

    # --- notas sem lançamento -------------------------------------------
    for numero, nota in notas_por_numero.items():
        categoria = classe(nota)
        if numero in lancamentos_por_numero:
            continue
        if categoria == "valida":
            div.append(Divergencia(
                numero, "Nota emitida não lançada",
                f"A nota {numero}, de {formatar_data(nota.data_emissao)} "
                f"para {nota.tomador_nome or 'tomador não informado'}, "
                "não aparece na escrituração. Receita omitida.",
                nota.valor_centavos, None))
            comp["Notas válidas não lançadas"] -= nota.valor_centavos or 0
        elif categoria == "fora_competencia":
            # Não lançar nota de outro mês está certo; registramos só a
            # existência dela, para ninguém "corrigir" lançando-a aqui.
            div.append(Divergencia(
                numero, "Nota fora da competência (não lançada)",
                f"A nota {numero} foi emitida em "
                f"{formatar_data(nota.data_emissao)}, fora da competência "
                f"{mes:02d}/{ano}, e não foi lançada — correto não lançar "
                "neste mês; conferir se entrou na competência dela.",
                nota.valor_centavos, None))
        elif categoria == "outro_prestador":
            div.append(Divergencia(
                numero, "Nota de outro prestador",
                f"O prestador da nota {numero} é "
                f"{nota.prestador_nome or 'não identificado'} "
                f"({mascarar_documento(nota.prestador_documento)}), diferente do prestador da "
                f"escrituração ({resultado.prestador_esperado}). "
                "Não foi lançada (correto), mas o XML não deveria estar "
                "nesta pasta.",
                nota.valor_centavos, None))
        # Cancelada e não lançada: situação correta, nenhuma divergência.

    # --- documento inválido (tomador na nota e/ou cliente no lançamento) -
    # Cuidado com falso positivo em massa: em base de teste/treinamento os
    # CNPJs costumam ser fictícios e TODOS falham no dígito verificador.
    # Se a maioria dos documentos distintos é inválida, o problema é da
    # base, não de cada nota: registramos uma observação única no resumo
    # em vez de dezenas de apontamentos. Documento inválido isolado
    # (minoria) continua sendo divergência. A comparação de documento
    # entre nota e lançamento ("cliente divergente") não é afetada.
    documentos_distintos = {chave_documento(n.tomador_documento)
                            for n in notas_por_numero.values()
                            if n.tomador_documento}
    documentos_distintos |= {chave_documento(l.cliente_documento)
                             for l in lancamentos if l.cliente_documento}
    invalidos = {d for d in documentos_distintos if not documento_valido(d)}
    base_ficticia = bool(documentos_distintos) and \
        len(invalidos) > len(documentos_distintos) / 2
    if base_ficticia:
        resultado.observacoes.append(
            f"{len(invalidos)} de {len(documentos_distintos)} documentos "
            "distintos não passam na validação dos dígitos verificadores "
            "de CPF/CNPJ: a base parece usar documentos fictícios. Por "
            "isso, documento inválido não foi apontado nota a nota; a "
            "divergência de documento entre nota e lançamento continua "
            "sendo apontada normalmente.")
    else:
        for numero, nota in notas_por_numero.items():
            if nota.tomador_documento and not documento_valido(nota.tomador_documento):
                div.append(Divergencia(
                    numero, "Documento do cliente inválido",
                    f"O CPF/CNPJ do tomador na nota {numero} "
                    f"({mascarar_documento(nota.tomador_documento)}) não passa na validação dos "
                    "dígitos verificadores.",
                    nota.valor_centavos, None))
        for lanc in lancamentos:
            if lanc.cliente_documento and not documento_valido(lanc.cliente_documento):
                # Se o lançamento apenas copiou o documento inválido da
                # nota, a divergência já foi apontada na nota.
                nota = notas_por_numero.get(lanc.numero)
                if nota and chave_documento(nota.tomador_documento) == \
                        chave_documento(lanc.cliente_documento):
                    continue
                div.append(Divergencia(
                    lanc.numero or "—", "Documento do cliente inválido",
                    f"O CPF/CNPJ lançado na linha {lanc.linha} "
                    f"({mascarar_documento(lanc.cliente_documento)}) não passa na validação dos "
                    "dígitos verificadores.",
                    nota.valor_centavos if nota else None, lanc.valor_centavos))

    # --- d) totais da etapa extra ---------------------------------------
    # Total emitido: só notas válidas (não canceladas, na competência, do
    # prestador da escrituração). É a receita que DEVERIA estar escriturada.
    resultado.total_emitido_centavos = sum(
        n.valor_centavos or 0 for n in notas_por_numero.values()
        if classe(n) == "valida")
    # Total escriturado: soma de tudo que foi lançado, do jeito que está
    # (inclui duplicidades, canceladas etc.) — é o que a contabilidade tem.
    resultado.total_escriturado_centavos = sum(
        l.valor_centavos or 0 for l in lancamentos)
    # A explicação é uma identidade contábil: a soma dos componentes tem
    # de ser exatamente (escriturado − emitido). Se um dia não fechar,
    # isso aparece no resumo como resíduo, em vez de sumir silenciosamente.
    ordem = ["Lançamentos sem nota correspondente",
             "Lançamentos duplicados (excedentes)",
             "Notas canceladas lançadas",
             "Notas fora da competência lançadas",
             "Notas de outro prestador lançadas",
             "Diferenças de valor nos lançamentos casados",
             "Notas válidas não lançadas"]
    resultado.explicacao = [(rotulo, comp[rotulo]) for rotulo in ordem
                            if comp[rotulo] != 0]
    residuo = (resultado.total_escriturado_centavos
               - resultado.total_emitido_centavos
               - sum(v for _, v in resultado.explicacao))
    if residuo != 0:
        resultado.explicacao.append(("Resíduo não explicado (verificar)", residuo))

    def chave_ordenacao(d):
        numero = int(d.numero) if d.numero.isdigit() else float("inf")
        return (numero, d.numero, d.tipo)
    resultado.divergencias.sort(key=chave_ordenacao)
    return resultado


# ---------------------------------------------------------------------------
# 5) SAÍDAS — divergencias.csv, resumo.txt e relatorio.html
# ---------------------------------------------------------------------------

def escrever_csv(resultado, caminho):
    """CSV com ";" e valores em formato brasileiro, pronto para o Excel."""
    with open(caminho, "w", newline="", encoding="utf-8-sig") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow(["numero_nota", "tipo", "detalhe",
                           "valor_nota", "valor_lancamento"])
        for d in resultado.divergencias:
            escritor.writerow([d.numero, d.tipo, d.detalhe,
                               formatar_valor_br(d.valor_nota_centavos),
                               formatar_valor_br(d.valor_lancamento_centavos)])


def _texto_resumo(resultado, notas, lancamentos):
    ano, mes = resultado.competencia or (None, None)
    competencia = f"{mes:02d}/{ano}" if ano else "não identificada"
    canceladas = [n for n in notas if n.cancelada and not n.erro]
    diferenca = (resultado.total_escriturado_centavos
                 - resultado.total_emitido_centavos)
    linhas = [
        "CONFERÊNCIA NFS-e × ESCRITURAÇÃO DE RECEITAS",
        f"Competência: {competencia} (inferida do mês de emissão mais frequente)",
        f"Prestador da escrituração: {resultado.prestador_esperado}",
        "",
        f"Notas lidas dos XML: {len(notas)} "
        f"({len(canceladas)} cancelada(s), "
        f"{sum(1 for n in notas if n.erro)} inválida(s)/incompleta(s))",
        f"Lançamentos na escrituração: {len(lancamentos)}",
        f"Divergências encontradas: {len(resultado.divergencias)}",
        "",
        "Divergências por tipo:",
    ]
    contagem = Counter(d.tipo for d in resultado.divergencias)
    if contagem:
        linhas += [f"  - {tipo}: {qtd}"
                   for tipo, qtd in sorted(contagem.items())]
    else:
        linhas.append("  (nenhuma — escrituração confere com as notas)")
    linhas += [
        "",
        "TOTAIS (etapa extra)",
        f"  Total emitido (notas válidas na competência, sem as canceladas): "
        f"R$ {formatar_valor_br(resultado.total_emitido_centavos)}",
        f"  Total escriturado (soma de todos os lançamentos): "
        f"R$ {formatar_valor_br(resultado.total_escriturado_centavos)}",
        f"  Diferença (escriturado − emitido): "
        f"R$ {formatar_valor_br(diferenca)}",
        "",
        "Explicação da diferença, linha a linha:",
    ]
    if resultado.explicacao:
        for rotulo, valor in resultado.explicacao:
            sinal = "+" if valor > 0 else "−"
            linhas.append(f"  {sinal} R$ {formatar_valor_br(abs(valor)):>12}  {rotulo}")
        linhas.append(f"  = R$ {formatar_valor_br(diferenca):>12}  "
                      "Diferença total (escriturado − emitido)")
    else:
        linhas.append("  Sem diferença: o total escriturado é exatamente "
                      "o total emitido válido.")
    if resultado.observacoes:
        linhas += ["", "Observações:"]
        linhas += [f"  - {obs}" for obs in resultado.observacoes]
    linhas += [
        "",
        "Notas de método:",
        "  - O XML é o documento oficial; a escrituração foi conferida contra ele.",
        "  - Diferença só de formatação (máscara de CNPJ, acento/caixa no nome,",
        "    formato de data, zeros à esquerda, 1.234,56 × 1234.56) não é divergência.",
        "  - Nota cancelada e não lançada está correta e não gera divergência.",
        "  - Valores comparados em centavos inteiros, sem erro de arredondamento de float.",
        "  - Documento de cliente sai mascarado nas saídas (só 2 dígitos de cada",
        "    ponta); a comparação interna usa o documento completo.",
    ]
    return "\n".join(linhas) + "\n"


def escrever_resumo(resultado, notas, lancamentos, caminho):
    Path(caminho).write_text(_texto_resumo(resultado, notas, lancamentos),
                             encoding="utf-8")


# Severidade de cada tipo para o relatório HTML: alta afeta o total do
# mês; média afeta competência/cadastro; baixa é ajuste fino.
_SEVERIDADE = {
    "Nota emitida não lançada": "alta",
    "Lançamento sem nota correspondente": "alta",
    "Valor divergente": "alta",
    "Nota lançada mais de uma vez": "alta",
    "Nota cancelada lançada": "alta",
    "Nota de outro prestador": "alta",
    "Nota fora da competência lançada": "alta",
    "XML inválido ou incompleto": "alta",
    "Cliente divergente": "media",
    "Data do lançamento fora da competência": "media",
    "Documento do cliente inválido": "media",
    "Valor inválido no lançamento": "media",
    "Nota duplicada nos arquivos XML": "media",
    "Diferença de arredondamento (1 centavo)": "baixa",
    "Data do lançamento diferente da emissão": "baixa",
    "Nota fora da competência (não lançada)": "baixa",
}


def escrever_html(resultado, notas, lancamentos, caminho):
    """Gera o relatorio.html.

    Se existir modelo-relatorio.html ao lado deste script (template do
    especialista de frontend), ele é a base: substituímos os marcadores
    {{TITULO}}, {{SUBTITULO}}, {{CARTOES_RESUMO}}, {{LINHAS_DIVERGENCIAS}},
    {{TOTAIS}} e {{RODAPE}}. Sem o template, geramos uma página simples
    própria, clara e imprimível. Todo texto vindo dos arquivos passa por
    html.escape antes de entrar na página.
    """
    ano, mes = resultado.competencia or (None, None)
    competencia = f"{mes:02d}/{ano}" if ano else "—"
    # No relatório, diferença = emitido − escriturado (convenção do
    # template); no resumo.txt usamos escriturado − emitido. Os dois
    # textos dizem a convenção explicitamente para não confundir.
    diferenca = (resultado.total_emitido_centavos
                 - resultado.total_escriturado_centavos)
    notas_por_numero = {n.numero: n for n in notas if n.numero and not n.erro}
    lanc_por_numero = {}
    for lanc in lancamentos:
        lanc_por_numero.setdefault(lanc.numero, lanc)
    numeros_com_divergencia = {d.numero for d in resultado.divergencias}
    sem_divergencia = sum(1 for numero in notas_por_numero
                          if numero not in numeros_com_divergencia)

    def moeda(centavos):
        return "—" if centavos is None else f"R$ {formatar_valor_br(centavos)}"

    modelo = Path(__file__).resolve().parent / "modelo-relatorio.html"
    if modelo.exists():
        # Ordenação do template: severidade alta primeiro; dentro dela,
        # maior diferença absoluta (nota − lançamento) primeiro.
        peso = {"alta": 0, "media": 1, "baixa": 2}
        ordenadas = sorted(
            resultado.divergencias,
            key=lambda d: (peso[_SEVERIDADE.get(d.tipo, "media")],
                           -abs((d.valor_nota_centavos or 0)
                                - (d.valor_lancamento_centavos or 0))))
        linhas = []
        for d in ordenadas:
            severidade = _SEVERIDADE.get(d.tipo, "media")
            rotulo = {"alta": "Alta", "media": "Média", "baixa": "Baixa"}[severidade]
            nota = notas_por_numero.get(d.numero)
            lanc = lanc_por_numero.get(d.numero)
            data_ref = (nota.data_emissao if nota else
                        lanc.data if lanc else None)
            envolvido_nome = (nota.tomador_nome if nota and nota.tomador_nome
                              else lanc.cliente_nome if lanc else "")
            envolvido_doc = (nota.tomador_documento
                             if nota and nota.tomador_documento
                             else lanc.cliente_documento if lanc else "")
            dif = (d.valor_nota_centavos or 0) - (d.valor_lancamento_centavos or 0)
            classe_dif = "dif--pos" if dif > 0 else "dif--neg" if dif < 0 else "dif--zero"
            sinal = "+ " if dif > 0 else "− " if dif < 0 else ""
            linhas.append(
                f'<tr class="linha-div sev-{severidade}" '
                f'data-severidade="{severidade}" '
                f'data-tipo="{html.escape(normalizar_texto(d.tipo).replace(" ", "-"))}">'
                f'<td><span class="selo selo--{severidade}">{rotulo}</span></td>'
                f'<td class="cel-divergencia"><strong>{html.escape(d.tipo)}</strong>'
                f'<span>{html.escape(d.detalhe)}</span></td>'
                f'<td class="cel-nota"><span class="mono">{html.escape(d.numero)}</span>'
                f'<span>{formatar_data(data_ref)}</span></td>'
                f'<td class="cel-envolvido"><span>{html.escape(envolvido_nome or "—")}</span>'
                f'<span class="mono">{html.escape(mascarar_documento(envolvido_doc))}</span></td>'
                f'<td class="num{"" if d.valor_nota_centavos is not None else " num--ausente"}">'
                f'{moeda(d.valor_nota_centavos)}</td>'
                f'<td class="num{"" if d.valor_lancamento_centavos is not None else " num--ausente"}">'
                f'{moeda(d.valor_lancamento_centavos)}</td>'
                f'<td class="num dif {classe_dif}">{sinal}R$ {formatar_valor_br(abs(dif))}</td>'
                "</tr>")
        if not linhas:
            linhas = ['<tr class="linha-vazia"><td colspan="7">Nenhuma '
                      'divergência encontrada. Todas as notas conferem com '
                      'a escrituração.</td></tr>']
        cartoes = f"""
      <div class="cartao">
        <span class="cartao__rotulo">Notas analisadas</span>
        <span class="cartao__valor">{len(notas)}</span>
        <span class="cartao__nota">{len(lancamentos)} lançamentos no CSV</span>
      </div>
      <div class="cartao cartao--ok">
        <span class="cartao__rotulo">Notas sem divergência</span>
        <span class="cartao__valor">{sem_divergencia}</span>
        <span class="cartao__nota">de {len(notas_por_numero)} notas válidas lidas</span>
      </div>
      <div class="cartao {'cartao--critico' if resultado.divergencias else 'cartao--ok'}">
        <span class="cartao__rotulo">Apontamentos</span>
        <span class="cartao__valor">{len(resultado.divergencias)}</span>
        <span class="cartao__nota">divergências a conferir na tabela abaixo</span>
      </div>
      <div class="cartao {'cartao--atencao' if diferenca else 'cartao--ok'}">
        <span class="cartao__rotulo">Diferença líquida</span>
        <span class="cartao__valor">R$ {formatar_valor_br(diferenca)}</span>
        <span class="cartao__nota">emitido válido − escriturado</span>
      </div>"""
        # Explicação com o sinal invertido em relação ao resumo.txt,
        # porque aqui a diferença é emitido − escriturado.
        if resultado.explicacao:
            itens = "; ".join(
                f"{html.escape(rotulo.lower())}: "
                f"{'+' if -valor > 0 else '−'} R$ {formatar_valor_br(abs(valor))}"
                for rotulo, valor in resultado.explicacao)
            explicacao = (f"<strong>De onde vem a diferença:</strong> {itens}. "
                          "A soma desses componentes é exatamente a diferença "
                          "entre o total emitido válido e o total escriturado.")
        else:
            explicacao = ("<strong>Sem diferença:</strong> o total escriturado "
                          "é exatamente o total emitido válido.")
        classe_diferenca = "total-item--diferenca" if diferenca else "total-item--zerado"
        percentual = (f"{abs(diferenca) / resultado.total_emitido_centavos * 100:.2f}%"
                      .replace(".", ",") + " do total emitido"
                      if resultado.total_emitido_centavos else "")
        totais = f"""
    <div class="totais">
      <div class="total-item">
        <span class="total-item__rotulo">Total emitido (XML)</span>
        <span class="total-item__valor">R$ {formatar_valor_br(resultado.total_emitido_centavos)}</span>
        <span class="total-item__nota">notas válidas na competência, sem as canceladas</span>
      </div>
      <div class="total-item">
        <span class="total-item__rotulo">Total escriturado (CSV)</span>
        <span class="total-item__valor">R$ {formatar_valor_br(resultado.total_escriturado_centavos)}</span>
        <span class="total-item__nota">{len(lancamentos)} lançamentos contábeis</span>
      </div>
      <div class="total-item {classe_diferenca}">
        <span class="total-item__rotulo">Diferença (emitido − escriturado)</span>
        <span class="total-item__valor">{'+ ' if diferenca > 0 else '− ' if diferenca < 0 else ''}R$ {formatar_valor_br(abs(diferenca))}</span>
        <span class="total-item__nota">{percentual}</span>
      </div>
    </div>
    <p class="totais__explicacao">{explicacao}</p>"""
        pagina = modelo.read_text(encoding="utf-8")
        pagina = (pagina
                  .replace("{{TITULO}}", "Conferência de notas fiscais de serviço")
                  .replace("{{SUBTITULO}}",
                           f"Competência {competencia} · "
                           f"{html.escape(resultado.prestador_esperado)} · "
                           "NFS-e (XML) × escrituração contábil (CSV)")
                  .replace("{{CARTOES_RESUMO}}", cartoes)
                  .replace("{{LINHAS_DIVERGENCIAS}}", "\n".join(linhas))
                  .replace("{{TOTAIS}}", totais)
                  .replace("{{RODAPE}}",
                           "<p>Gerado por conferir.py a partir dos XML das "
                           "notas (documento oficial) e do CSV da escrituração. "
                           "Diferença só de formatação (máscara de CNPJ, "
                           "acento/caixa, formato de data, zeros à esquerda) "
                           "não é divergência.</p>"))
        Path(caminho).write_text(pagina, encoding="utf-8")
        return

    # Sem template: página simples própria, fundo claro, imprimível.
    linhas_tabela = "\n".join(
        "<tr>"
        f"<td class='num'>{html.escape(d.numero)}</td>"
        f"<td>{html.escape(d.tipo)}</td>"
        f"<td>{html.escape(d.detalhe)}</td>"
        f"<td class='valor'>{formatar_valor_br(d.valor_nota_centavos)}</td>"
        f"<td class='valor'>{formatar_valor_br(d.valor_lancamento_centavos)}</td>"
        "</tr>"
        for d in resultado.divergencias)
    if not linhas_tabela:
        linhas_tabela = ("<tr><td colspan='5'>Nenhuma divergência: a "
                         "escrituração confere com as notas.</td></tr>")
    explicacao = "\n".join(
        f"<li>{'+' if v > 0 else '−'} R$ {formatar_valor_br(abs(v))} — "
        f"{html.escape(rotulo)}</li>"
        for rotulo, v in resultado.explicacao) or \
        "<li>Sem diferença entre escriturado e emitido.</li>"
    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Conferência NFS-e × Escrituração — {competencia}</title>
<style>
  body {{ font-family: Georgia, 'Times New Roman', serif; background: #faf7f0;
         color: #263238; margin: 0; padding: 2rem 1rem; }}
  main {{ max-width: 960px; margin: 0 auto; background: #fffdf8;
          border: 1px solid #e3d9c6; border-top: 6px solid #0f766e;
          padding: 2rem; box-shadow: 0 2px 12px rgba(60,50,20,.08); }}
  h1 {{ font-size: 1.5rem; margin: 0 0 .25rem; color: #134e4a; }}
  h2 {{ font-size: 1.1rem; color: #134e4a; margin-top: 2rem; }}
  .subtitulo {{ color: #607d8b; margin-top: 0; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 1rem;
           font-family: 'Segoe UI', Arial, sans-serif; font-size: .92rem; }}
  th {{ background: #0f766e; color: #fff; text-align: left; padding: .6rem; }}
  td {{ padding: .6rem; border-bottom: 1px solid #e7e0cf; vertical-align: top; }}
  tr:nth-child(even) td {{ background: #faf7f0; }}
  .num {{ font-weight: bold; white-space: nowrap; }}
  .valor {{ text-align: right; white-space: nowrap; }}
  th.valor {{ text-align: right; }}
  footer {{ margin-top: 2rem; color: #78909c; font-size: .85rem; }}
  @media print {{ body {{ background: #fff; padding: 0; }}
                  main {{ box-shadow: none; border: none; }} }}
</style>
</head>
<body>
<main>
  <h1>Conferência NFS-e × Escrituração de Receitas</h1>
  <p class="subtitulo">Competência {competencia} · Prestador: {html.escape(resultado.prestador_esperado)}<br>
  {len(notas)} notas lidas dos XML · {len(lancamentos)} lançamentos · {len(resultado.divergencias)} divergência(s)</p>
  <h2>Totais</h2>
  <p>Total emitido válido: <strong>R$ {formatar_valor_br(resultado.total_emitido_centavos)}</strong><br>
  Total escriturado: <strong>R$ {formatar_valor_br(resultado.total_escriturado_centavos)}</strong><br>
  Diferença (emitido − escriturado): <strong>R$ {formatar_valor_br(diferenca)}</strong></p>
  <p>Explicação da diferença (escriturado − emitido), linha a linha:</p>
  <ul>{explicacao}</ul>
  <h2>Divergências encontradas</h2>
  <table>
    <thead><tr><th>Nota</th><th>Tipo de divergência</th><th>Detalhe</th>
    <th class="valor">Valor da nota (R$)</th>
    <th class="valor">Valor lançado (R$)</th></tr></thead>
    <tbody>{linhas_tabela}</tbody>
  </table>
  <footer>Gerado por conferir.py — o XML é o documento oficial; diferença
  só de formatação não é divergência.</footer>
</main>
</body>
</html>
"""
    Path(caminho).write_text(pagina, encoding="utf-8")


# ---------------------------------------------------------------------------
# 6) PONTO DE ENTRADA
# ---------------------------------------------------------------------------

def localizar_entradas(pasta_dados):
    """Encontra a pasta de XML e o CSV da escrituração, com erro claro."""
    pasta = Path(pasta_dados)
    if not pasta.is_dir():
        raise SystemExit(
            f"Erro: a pasta de dados '{pasta_dados}' não existe.\n"
            "Esperado: uma pasta com a subpasta 'xml/' (notas) e o CSV da "
            "escrituração. Uso: python3 conferir.py [pasta_dados] [pasta_saida]")
    # Tolerância: se os dados vieram dentro de uma subpasta única
    # (ex.: dados/Teste_Pratico_Dados/xml/...), descemos um nível.
    if not (pasta / "xml").is_dir() and not list(pasta.glob("*.csv")):
        candidatas = [d for d in sorted(pasta.iterdir())
                      if d.is_dir() and (d / "xml").is_dir()]
        if len(candidatas) == 1:
            pasta = candidatas[0]
    pasta_xml = pasta / "xml"
    if not pasta_xml.is_dir():
        # Tolerância: XML soltos na própria pasta de dados.
        if list(pasta.glob("*.xml")):
            pasta_xml = pasta
        else:
            raise SystemExit(
                f"Erro: não encontrei a subpasta 'xml/' dentro de '{pasta_dados}' "
                "nem arquivos .xml soltos nela.")
    if not list(pasta_xml.glob("*.xml")) and not list(pasta_xml.glob("*.XML")):
        raise SystemExit(f"Erro: nenhum arquivo .xml encontrado em '{pasta_xml}'.")
    csvs = sorted(pasta.glob("*.csv"))
    if not csvs:
        raise SystemExit(
            f"Erro: nenhum CSV de escrituração encontrado em '{pasta_dados}'.")
    # Se houver mais de um CSV, prefere o que tiver "escritura" no nome.
    csv_escrituracao = next(
        (c for c in csvs if "escritura" in normalizar_texto(c.name)), csvs[0])
    return pasta_xml, csv_escrituracao


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pasta_dados = argv[0] if len(argv) > 0 else "dados"
    pasta_saida = Path(argv[1]) if len(argv) > 1 else Path("saida")
    pasta_xml, caminho_csv = localizar_entradas(pasta_dados)
    notas = ler_notas(pasta_xml)
    try:
        lancamentos, avisos = ler_escrituracao(caminho_csv)
    except ValueError as exc:
        raise SystemExit(f"Erro ao ler a escrituração: {exc}")
    resultado = conferir(notas, lancamentos)
    resultado.observacoes = avisos + resultado.observacoes
    pasta_saida.mkdir(parents=True, exist_ok=True)
    escrever_csv(resultado, pasta_saida / "divergencias.csv")
    escrever_resumo(resultado, notas, lancamentos, pasta_saida / "resumo.txt")
    escrever_html(resultado, notas, lancamentos, pasta_saida / "relatorio.html")
    diferenca = (resultado.total_escriturado_centavos
                 - resultado.total_emitido_centavos)
    print(f"Notas lidas: {len(notas)} | Lançamentos: {len(lancamentos)} | "
          f"Divergências: {len(resultado.divergencias)}")
    print(f"Total emitido válido: R$ {formatar_valor_br(resultado.total_emitido_centavos)} | "
          f"Total escriturado: R$ {formatar_valor_br(resultado.total_escriturado_centavos)} | "
          f"Diferença: R$ {formatar_valor_br(diferenca)}")
    print(f"Saídas em {pasta_saida}/: divergencias.csv, resumo.txt, relatorio.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
