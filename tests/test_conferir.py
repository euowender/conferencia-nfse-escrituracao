#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Testes da ferramenta de conferência NFS-e × escrituração.

Rodar a partir da pasta partwork-desafio:
    python3 -m unittest discover -s tests -v
"""

import csv
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import conferir as modulo_conferir  # noqa: E402
from conferir import (  # noqa: E402
    Lancamento, Nota, chave_documento, conferir, documento_valido,
    escrever_html, formatar_valor_br, ler_escrituracao, ler_nota_xml,
    ler_notas, mascarar_documento, normalizar_nome,
    normalizar_numero_nota, parse_data, valor_para_centavos,
    _detectar_colunas,
)

RAIZ = Path(__file__).resolve().parent.parent
CNPJ_TECNOVA = "11222333000181"     # CNPJ válido (dígitos verificadores ok)
CNPJ_OUTRO = "44555666000181"
CPF_VALIDO = "52998224725"
CPF_OUTRO = "39053344705"


def nota(numero="1", **mudancas):
    base = dict(arquivo=f"nfse-{numero}.xml", numero=numero,
                numero_original=numero, data_emissao=date(2026, 11, 5),
                valor_centavos=100000, tomador_nome="Maria Clara Souza",
                tomador_documento=CPF_VALIDO,
                prestador_nome="Tecnova Serviços Digitais Ltda",
                prestador_documento=CNPJ_TECNOVA, cancelada=False)
    base.update(mudancas)
    return Nota(**base)


def lancamento(numero="1", **mudancas):
    base = dict(linha=2, numero=numero, numero_original=numero,
                data=date(2026, 11, 5), cliente_nome="Maria Clara Souza",
                cliente_documento=CPF_VALIDO, valor_centavos=100000)
    base.update(mudancas)
    return Lancamento(**base)


def tipos(resultado):
    return {(d.numero, d.tipo) for d in resultado.divergencias}


class TestNormalizacoes(unittest.TestCase):
    def test_valor_formatos(self):
        casos = {"1.234,56": 123456, "1234.56": 123456, "R$ 1.234,56": 123456,
                 "0,99": 99, "1.234": 123400, "1500": 150000,
                 "999,99": 99999, "1.000,00": 100000, "-50,00": -5000,
                 "10,005": 1001, "": None, "abc": None}
        for texto, esperado in casos.items():
            self.assertEqual(valor_para_centavos(texto), esperado, texto)

    def test_formatar_valor_br(self):
        self.assertEqual(formatar_valor_br(123456), "1.234,56")
        self.assertEqual(formatar_valor_br(-1402000), "-14.020,00")
        self.assertEqual(formatar_valor_br(None), "")

    def test_documento_mascara_e_zero_esquerda(self):
        self.assertEqual(chave_documento("01.234.567/0001-89"),
                         chave_documento("1234567000189"))
        self.assertTrue(documento_valido(CNPJ_TECNOVA))
        self.assertTrue(documento_valido(CPF_VALIDO))
        self.assertFalse(documento_valido("11222333000182"))
        self.assertFalse(documento_valido("11111111111"))
        self.assertFalse(documento_valido("123"))

    def test_nome_acento_caixa_sufixo(self):
        self.assertEqual(normalizar_nome("Padaria Pão Dourado Ltda."),
                         normalizar_nome("PADARIA PAO DOURADO"))
        self.assertNotEqual(normalizar_nome("Construtora Alicerce"),
                            normalizar_nome("Construtora Alicerce Filial Sul"))

    def test_numero_zeros_esquerda(self):
        self.assertEqual(normalizar_numero_nota("000001201"), "1201")
        self.assertEqual(normalizar_numero_nota("1201"), "1201")

    def test_datas_varios_formatos(self):
        esperado = date(2026, 11, 5)
        for texto in ("2026-11-05", "2026-11-05T10:30:00", "05/11/2026",
                      "05/11/2026 10:30", "2026-11-05T10:30:00-03:00"):
            self.assertEqual(parse_data(texto), esperado, texto)
        self.assertIsNone(parse_data("não é data"))


class TestColunasCsv(unittest.TestCase):
    def test_cabecalho_real_do_desafio(self):
        # Layout real: Documento=número, CNPJ cliente=documento do cliente.
        colunas = _detectar_colunas(
            ["Documento", "Data lançamento", "CNPJ cliente", "Cliente",
             "Valor", "Histórico"])
        self.assertEqual(colunas, {"numero": 0, "data": 1, "documento": 2,
                                   "cliente": 3, "valor": 4})

    def test_cabecalho_alternativo(self):
        colunas = _detectar_colunas(
            ["Nota", "Data", "Cliente", "CNPJ/CPF", "Valor"])
        self.assertEqual(colunas, {"numero": 0, "data": 1, "cliente": 2,
                                   "documento": 3, "valor": 4})

    def test_ler_csv_com_bom_e_mascara(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "escrituracao.csv"
            caminho.write_bytes(
                ("﻿Documento;Data lançamento;CNPJ cliente;Cliente;Valor;Histórico\n"
                 "000001201;01/11/2026;90.444.555/0001-66;Alfa Ltda;3.340,00;"
                 "Receita NFS-e 1201\n").encode("utf-8"))
            lancamentos, _ = ler_escrituracao(caminho)
        self.assertEqual(len(lancamentos), 1)
        lanc = lancamentos[0]
        self.assertEqual(lanc.numero, "1201")
        self.assertEqual(lanc.data, date(2026, 11, 1))
        self.assertEqual(lanc.cliente_documento, "90444555000166")
        self.assertEqual(lanc.valor_centavos, 334000)


class TestLeituraXml(unittest.TestCase):
    def _ler(self, conteudo):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "nota.xml"
            caminho.write_text(conteudo, encoding="utf-8")
            return ler_nota_xml(caminho)

    def test_abrasf_com_cancelamento(self):
        n = self._ler(f"""<CompNfse><Nfse><InfNfse>
          <Numero>1222</Numero><DataEmissao>2026-11-22T10:00:00</DataEmissao>
          <PrestadorServico><IdentificacaoPrestador><CpfCnpj>
            <Cnpj>{CNPJ_TECNOVA}</Cnpj></CpfCnpj></IdentificacaoPrestador>
            <RazaoSocial>Tecnova</RazaoSocial></PrestadorServico>
          <TomadorServico><IdentificacaoTomador><CpfCnpj>
            <Cpf>{CPF_VALIDO}</Cpf></CpfCnpj></IdentificacaoTomador>
            <RazaoSocial>Maria</RazaoSocial></TomadorServico>
          <Servico><Valores><ValorServicos>2890.00</ValorServicos>
          </Valores></Servico></InfNfse></Nfse>
          <NfseCancelamento><Confirmacao>
            <DataHora>2026-11-23T09:15:00</DataHora>
            <Motivo>duplicidade</Motivo></Confirmacao></NfseCancelamento>
          </CompNfse>""")
        self.assertEqual(n.erro, "")
        self.assertTrue(n.cancelada)
        self.assertEqual(n.valor_centavos, 289000)
        self.assertEqual(n.tomador_documento, CPF_VALIDO)
        self.assertEqual(n.prestador_documento, CNPJ_TECNOVA)

    def test_tag_cancelamento_vazia_nao_cancela(self):
        n = self._ler(f"""<Nfse><InfNfse><Numero>1</Numero>
          <DataEmissao>2026-11-05</DataEmissao>
          <Servico><Valores><ValorServicos>10.00</ValorServicos></Valores></Servico>
          <Cancelamento/><Cancelada>false</Cancelada>
          </InfNfse></Nfse>""")
        self.assertFalse(n.cancelada)

    def test_situacao_cancelada(self):
        n = self._ler("""<Nota xmlns="http://exemplo.gov.br/nfse">
          <NumeroNota>7</NumeroNota><DataEmissao>2026-11-13</DataEmissao>
          <Situacao>Cancelada</Situacao>
          <ValorTotalServicos>900.00</ValorTotalServicos></Nota>""")
        self.assertTrue(n.cancelada)
        self.assertEqual(n.numero, "7")

    def test_xml_malformado_e_incompleto(self):
        self.assertIn("malformado", self._ler("<Nfse><Numero>1").erro)
        self.assertIn("não encontrado", self._ler(
            "<Nfse><Numero>1</Numero></Nfse>").erro)


class TestRegras(unittest.TestCase):
    def test_sem_divergencia(self):
        r = conferir([nota()], [lancamento()])
        self.assertEqual(r.divergencias, [])
        self.assertEqual(r.total_emitido_centavos, 100000)
        self.assertEqual(r.total_escriturado_centavos, 100000)
        self.assertEqual(r.explicacao, [])

    def test_nota_nao_lancada_e_lancamento_sem_nota(self):
        r = conferir([nota("1"), nota("2")], [lancamento("1"), lancamento("9")])
        self.assertIn(("2", "Nota emitida não lançada"), tipos(r))
        self.assertIn(("9", "Lançamento sem nota correspondente"), tipos(r))

    def test_valor_divergente_e_arredondamento(self):
        r = conferir([nota("1"), nota("2")],
                     [lancamento("1", valor_centavos=90000),
                      lancamento("2", valor_centavos=100001)])
        self.assertIn(("1", "Valor divergente"), tipos(r))
        self.assertIn(("2", "Diferença de arredondamento (1 centavo)"), tipos(r))

    def test_duplicidade(self):
        r = conferir([nota()], [lancamento(linha=2), lancamento(linha=3)])
        self.assertIn(("1", "Nota lançada mais de uma vez"), tipos(r))
        self.assertEqual(r.total_escriturado_centavos, 200000)

    def test_cancelada_lancada_e_nao_lancada(self):
        r = conferir([nota("1", cancelada=True), nota("2", cancelada=True)],
                     [lancamento("1")])
        self.assertEqual(tipos(r), {("1", "Nota cancelada lançada")})
        self.assertEqual(r.total_emitido_centavos, 0)

    def test_cliente_divergente_nome_e_documento(self):
        r = conferir([nota()], [lancamento(cliente_nome="Outra Pessoa",
                                           cliente_documento=CPF_OUTRO)])
        self.assertIn(("1", "Cliente divergente"), tipos(r))

    def test_data_fora_competencia_e_diferente(self):
        r = conferir([nota("1"), nota("2"), nota("3")],
                     [lancamento("1", data=date(2026, 12, 2)),
                      lancamento("2", data=date(2026, 11, 6)),
                      lancamento("3")])
        self.assertIn(("1", "Data do lançamento fora da competência"), tipos(r))
        self.assertIn(("2", "Data do lançamento diferente da emissão"), tipos(r))

    def test_convencao_data_lancamento_nao_inunda(self):
        # Maioria com data diferente = escrituração usa data do lançamento.
        notas = [nota(str(i)) for i in (1, 2, 3)]
        lancs = [lancamento(str(i), data=date(2026, 11, 28)) for i in (1, 2, 3)]
        r = conferir(notas, lancs)
        self.assertEqual(r.divergencias, [])
        self.assertTrue(any("data do lançamento contábil" in o
                            for o in r.observacoes))

    def test_nota_fora_competencia(self):
        notas = [nota("1"), nota("2"),
                 nota("3", data_emissao=date(2026, 10, 28)),
                 nota("4", data_emissao=date(2026, 10, 29))]
        r = conferir(notas, [lancamento("1"), lancamento("2"),
                             lancamento("3")])
        self.assertIn(("3", "Nota fora da competência lançada"), tipos(r))
        self.assertIn(("4", "Nota fora da competência (não lançada)"), tipos(r))
        self.assertEqual(r.total_emitido_centavos, 200000)

    def test_outro_prestador(self):
        notas = [nota("1"), nota("2"),
                 nota("3", prestador_nome="Outra Empresa",
                      prestador_documento=CNPJ_OUTRO)]
        r = conferir(notas, [lancamento("1"), lancamento("2"), lancamento("3")])
        self.assertIn(("3", "Nota de outro prestador"), tipos(r))
        self.assertEqual(r.total_emitido_centavos, 200000)

    def test_documento_invalido_isolado(self):
        notas = [nota("1"), nota("2", tomador_documento=CPF_OUTRO),
                 nota("3", tomador_documento="52998224726")]  # DV errado
        lancs = [lancamento("1"),
                 lancamento("2", cliente_documento=CPF_OUTRO),
                 lancamento("3", cliente_documento="52998224726")]
        r = conferir(notas, lancs)
        self.assertIn(("3", "Documento do cliente inválido"), tipos(r))

    def test_documentos_ficticios_nao_inundam(self):
        # Todos os documentos inválidos (base fictícia) = 1 observação.
        notas = [nota("1", tomador_documento="90444555000166"),
                 nota("2", tomador_documento="90111222000133")]
        lancs = [lancamento("1", cliente_documento="90444555000166"),
                 lancamento("2", cliente_documento="90111222000133")]
        r = conferir(notas, lancs)
        self.assertEqual(r.divergencias, [])
        self.assertTrue(any("fictícios" in o for o in r.observacoes))

    def test_nota_duplicada_xml_e_valor_invalido(self):
        r = conferir([nota("1"), nota("1", arquivo="copia.xml")],
                     [lancamento("1", valor_centavos=0)])
        self.assertIn(("1", "Nota duplicada nos arquivos XML"), tipos(r))
        self.assertIn(("1", "Valor inválido no lançamento"), tipos(r))

    def test_explicacao_fecha_com_a_diferenca(self):
        notas = [nota("1"), nota("2"), nota("3", cancelada=True)]
        lancs = [lancamento("1", valor_centavos=90000),
                 lancamento("3"), lancamento("9")]
        r = conferir(notas, lancs)
        diferenca = r.total_escriturado_centavos - r.total_emitido_centavos
        self.assertEqual(sum(v for _, v in r.explicacao), diferenca)


class TestEndurecimento(unittest.TestCase):
    """Máscara de documento e recusa de XML perigoso/ilegível."""

    def test_mascarar_documento(self):
        self.assertEqual(mascarar_documento("12345678000190"),
                         "12" + "•" * 10 + "90")
        self.assertEqual(mascarar_documento("529.982.247-25"),
                         "52" + "•" * 7 + "25")
        self.assertEqual(mascarar_documento("123"), "•••")
        self.assertEqual(mascarar_documento(""), "")

    def test_cliente_divergente_mostra_documento_mascarado(self):
        r = conferir([nota()], [lancamento(cliente_documento=CPF_OUTRO)])
        detalhe = next(d.detalhe for d in r.divergencias
                       if d.tipo == "Cliente divergente")
        self.assertIn(mascarar_documento(CPF_VALIDO), detalhe)
        self.assertIn(mascarar_documento(CPF_OUTRO), detalhe)
        self.assertNotIn(CPF_VALIDO, detalhe)
        self.assertNotIn(CPF_OUTRO, detalhe)

    def test_relatorio_html_mascara_documento(self):
        notas = [nota()]
        lancs = [lancamento(cliente_documento=CPF_OUTRO)]
        r = conferir(notas, lancs)
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "relatorio.html"
            escrever_html(r, notas, lancs, caminho)
            pagina = caminho.read_text(encoding="utf-8")
        self.assertNotIn(CPF_VALIDO, pagina)
        self.assertNotIn(CPF_OUTRO, pagina)
        self.assertIn(mascarar_documento(CPF_VALIDO), pagina)

    def _escrever_xml(self, tmp, nome, conteudo):
        caminho = Path(tmp) / nome
        if isinstance(conteudo, bytes):
            caminho.write_bytes(conteudo)
        else:
            caminho.write_text(conteudo, encoding="utf-8")
        return caminho

    def test_xml_com_doctype_e_entity_recusado(self):
        # Entidade interna é o vetor do billion laughs; a ferramenta
        # recusa o arquivo em vez de expandir a entidade.
        xml = ('<?xml version="1.0"?>'
               '<!DOCTYPE nfse [<!ENTITY x "valor">]>'
               '<nfse><numero>1</numero></nfse>')
        with tempfile.TemporaryDirectory() as tmp:
            nota_lida = ler_nota_xml(self._escrever_xml(tmp, "a.xml", xml))
        self.assertIn("DOCTYPE/ENTITY", nota_lida.erro)

    def test_xml_acima_do_limite_recusado(self):
        xml = "<nfse>" + " " * 5000 + "</nfse>"
        with tempfile.TemporaryDirectory() as tmp:
            caminho = self._escrever_xml(tmp, "grande.xml", xml)
            with mock.patch.object(modulo_conferir,
                                   "LIMITE_TAMANHO_XML_BYTES", 1024):
                nota_lida = ler_nota_xml(caminho)
        self.assertIn("tamanho", nota_lida.erro)

    def test_arquivo_ilegivel_vira_erro_sem_derrubar(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Diretório com sufixo .xml: existe, mas não é legível
            # como arquivo. E arquivo inexistente, idem.
            pasta = Path(tmp) / "pasta.xml"
            pasta.mkdir()
            self.assertIn("ilegível", ler_nota_xml(pasta).erro)
            self.assertIn("ilegível",
                          ler_nota_xml(Path(tmp) / "sumiu.xml").erro)

    def test_xml_perigoso_na_pasta_vira_divergencia_e_segue(self):
        xml_bom = ('<nfse><numero>1</numero>'
                   '<dataEmissao>2026-11-05</dataEmissao>'
                   '<valorServicos>1000.00</valorServicos></nfse>')
        xml_ruim = ('<?xml version="1.0"?>'
                    '<!DOCTYPE nfse [<!ENTITY x "y">]><nfse/>')
        with tempfile.TemporaryDirectory() as tmp:
            self._escrever_xml(tmp, "boa.xml", xml_bom)
            self._escrever_xml(tmp, "ruim.xml", xml_ruim)
            notas = ler_notas(tmp)
        r = conferir(notas, [lancamento("1")])
        self.assertIn(("—", "XML inválido ou incompleto"), tipos(r))
        self.assertEqual(r.total_emitido_centavos, 100000)


class TestPontaAPontaExemplo(unittest.TestCase):
    """Confere dados-exemplo contra o GABARITO.md."""

    def test_exemplo_contra_gabarito(self):
        notas = ler_notas(RAIZ / "dados-exemplo" / "xml")
        lancamentos, _ = ler_escrituracao(
            RAIZ / "dados-exemplo" / "escrituracao_receitas_nov2026.csv")
        r = conferir(notas, lancamentos)
        esperado = {
            ("2", "Data do lançamento diferente da emissão"),
            ("3", "Nota emitida não lançada"),
            ("4", "Valor divergente"),
            ("5", "Nota lançada mais de uma vez"),
            ("6", "Nota cancelada lançada"),
            ("8", "Cliente divergente"),
            ("9", "Data do lançamento fora da competência"),
            ("10", "Nota fora da competência lançada"),
            ("11", "Nota de outro prestador"),
            ("12", "Diferença de arredondamento (1 centavo)"),
            ("13", "Documento do cliente inválido"),
            ("99", "Lançamento sem nota correspondente"),
        }
        self.assertEqual(tipos(r), esperado)
        # Armadilhas: nota 1 (formatação) e nota 7 (cancelada não lançada).
        self.assertNotIn("1", {d.numero for d in r.divergencias})
        self.assertNotIn("7", {d.numero for d in r.divergencias})
        self.assertEqual(r.total_emitido_centavos, 1406455)
        self.assertEqual(r.total_escriturado_centavos, 1659456)


@unittest.skipUnless(
    (RAIZ / "dados" / "Teste_Pratico_Dados").is_dir(),
    "dados reais não presentes nesta cópia")
class TestPontaAPontaDadosReais(unittest.TestCase):
    def test_dados_reais(self):
        pasta = RAIZ / "dados" / "Teste_Pratico_Dados"
        notas = ler_notas(pasta / "xml")
        lancamentos, _ = ler_escrituracao(
            pasta / "escrituracao_receitas_nov2026.csv")
        r = conferir(notas, lancamentos)
        self.assertEqual(len(notas), 30)
        self.assertEqual(len(lancamentos), 29)
        self.assertEqual(tipos(r), {
            ("1205", "Nota emitida não lançada"),
            ("1209", "Valor divergente"),
            ("1211", "Nota lançada mais de uma vez"),
            ("1214", "Nota emitida não lançada"),
            ("1216", "Cliente divergente"),
            ("1218", "Valor divergente"),
            ("1222", "Nota cancelada lançada"),
            ("1225", "Valor divergente"),
            ("1227", "Nota emitida não lançada"),
            ("1231", "Lançamento sem nota correspondente"),
        })
        self.assertEqual(r.total_emitido_centavos, 14337000)
        self.assertEqual(r.total_escriturado_centavos, 12935000)


if __name__ == "__main__":
    unittest.main()
