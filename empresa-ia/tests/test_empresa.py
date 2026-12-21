"""Testes da Empresa IA (modo simulado, sem gastar API). Rode: python3 -m unittest discover -s tests -v"""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ["EMPRESA_MOCK"] = "1"
APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))

import sondas  # noqa: E402
import vistoria_app  # noqa: E402
from agentes import AGENTES, DEPARTAMENTOS  # noqa: E402
from empresa import Empresa, IdeiaReprovada  # noqa: E402
from llm import extrair_json  # noqa: E402

CFG = json.loads((APP / "config.json").read_text(encoding="utf-8"))


def nova_empresa():
    return Empresa(CFG, Path(tempfile.mkdtemp()))


class TestOrganograma(unittest.TestCase):
    def test_todos_os_agentes_tem_departamento(self):
        nos_departamentos = [k for v in DEPARTAMENTOS.values() for k in v]
        self.assertEqual(sorted(nos_departamentos), sorted(AGENTES))
        for papel in ("pesquisador", "ideias", "arquiteto", "designer", "artista", "mestre_obras", "pedreiro_back",
                      "pedreiro_front", "testador", "seguranca", "seo", "acessibilidade", "juiz"):
            self.assertIn(papel, AGENTES)


class TestPipeline(unittest.TestCase):
    def test_pipeline_completo(self):
        e = nova_empresa()
        self.assertTrue(e.rodar())
        docs = {p.name for p in (e.base / "projeto" / "docs").iterdir()}
        for d in ("00_pesquisa_ciclo_1.json", "01_ideia_escolhida.json", "04_DESIGN.md", "05_PLANO_DE_OBRA.json",
                  "07_VISTORIA_rodada_1.md", "07_REFORMA_rodada_1.json", "07_VISTORIA_rodada_2.md"):
            self.assertIn(d, docs)
        ideia = json.loads((e.base / "projeto" / "docs" / "01_ideia_escolhida.json").read_text())
        self.assertIn("dor", ideia)  # a ideia carrega a dor e as evidências que a justificam
        self.assertGreaterEqual(len(ideia["dor"]["evidencias"]), 3)
        self.assertTrue((e.base / "RELATORIO_MATINAL.md").exists())

    def test_pesquisa_vem_antes_das_ideias(self):
        e = nova_empresa()
        ordem = []
        for chave in ("pesquisador", "ideias"):
            original = e.a[chave].json

            def espiao(*a, _c=chave, _o=original, **k):
                ordem.append(_c)
                return _o(*a, **k)
            e.a[chave].json = espiao
        e.fase_ideacao()
        self.assertEqual(ordem[:3], ["pesquisador", "ideias", "pesquisador"])

    def test_nada_aprovado_nada_construido(self):
        e = nova_empresa()
        e.tribunal.julgar = lambda *a, **k: {"veredito": "REPROVADO", "nota": 3.0, "condicoes": [], "fundamentacao": "genérica"}
        with self.assertRaises(IdeiaReprovada):
            e.rodar()
        self.assertFalse(e.mem.get("ok:3_arquitetura"))
        self.assertFalse((e.base / "projeto" / "app").exists())
        self.assertEqual(e.mem.get("ciclo_pesquisa"), CFG["pipeline"]["ciclos_pesquisa"])

    def test_dor_sem_evidencia_e_descartada(self):
        e = nova_empresa()
        orig = e.a["pesquisador"].json

        def sem_prova(tarefa, formato, *a, **k):
            if "dores" in formato:
                return {"dores": [{"id": "D1", "dor": "achismo", "evidencias": [{"url": "", "trecho": "eu acho"}]}]}
            return orig(tarefa, formato, *a, **k)
        e.a["pesquisador"].json = sem_prova
        with self.assertRaises(IdeiaReprovada):
            e.fase_ideacao()

    def test_ideia_que_nao_cita_dor_e_ignorada(self):
        e = nova_empresa()
        orig = e.a["ideias"].json
        e.a["ideias"].json = lambda *a, **k: {"ideias": [{"nome": "Genérica", "dor_id": "D99"}]}
        with self.assertRaises(IdeiaReprovada):
            e.fase_ideacao()
        e.a["ideias"].json = orig

    def test_parar_e_retomar(self):
        e = nova_empresa()
        (e.base / "PARAR").touch()
        from empresa import ParadaSolicitada
        with self.assertRaises(ParadaSolicitada):
            e.rodar()
        (e.base / "PARAR").unlink()
        self.assertTrue(e.rodar())


class TestSegurancaDaObra(unittest.TestCase):
    def test_caminho_fora_do_projeto(self):
        e = nova_empresa()
        for ruim in ("../../etc/passwd", "/etc/x", "a/../../b"):
            with self.assertRaises(ValueError):
                e.caminho_seguro(ruim)

    def test_extrair_json(self):
        self.assertEqual(extrair_json('texto ```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extrair_json('ok {"b": [1]} lixo {'), {"b": [1]})


class _Pagina(http.server.BaseHTTPRequestHandler):
    corpo = b"<html><body><img src=x.png><input name=q></body></html>"

    def do_GET(self):
        self.send_response(200 if self.path in ("/", "/ok") else 404)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "s=1")
        self.end_headers()
        self.wfile.write(self.corpo if self.path == "/" else _BOA)

    def log_message(self, *a):
        pass


_BOA = (b'<!doctype html><html lang="pt-BR"><head><title>Produto bom para lojistas</title>'
        b'<meta name="viewport" content="width=device-width"><meta name="description" content="' + b"x" * 80 +
        b'"><link rel="canonical" href="/"><link rel="icon" href="/f.svg"><meta property="og:title" content="t">'
        b'</head><body><h1>Oi</h1><label for="q">Busca</label><input id="q" name="q"><img src="a.png" alt="a"></body></html>')


class TestSondas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pagina)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_pagina_ruim_gera_achados(self):
        achados = sondas.checar_site(self.url, ["/"])
        textos = " ".join(a["achado"] for a in achados)
        for esperado in ("Sem <title>", "meta description", "viewport", "HttpOnly", "sem alt", "Campos sem <label",
                         "Content-Security-Policy".lower()):
            self.assertIn(esperado.lower(), textos.lower())

    def test_pagina_boa_tem_menos_achados(self):
        ruim = sondas.checar_pagina(self.url + "/", "/")
        boa = sondas.checar_pagina(self.url + "/", "/ok")
        areas_boa = {a["area"] for a in boa}
        self.assertLess(len(boa), len(ruim))
        self.assertNotIn("acessibilidade", areas_boa)


class TestAppEmTeste(unittest.TestCase):
    def test_sobe_e_derruba_o_app(self):
        pasta = tempfile.mkdtemp()
        cfg = {"executar_app": True, "comando": f"{sys.executable} -m http.server 8765 --bind 127.0.0.1",
               "url": "http://127.0.0.1:8765/"}
        os.environ["ANTHROPIC_API_KEY"] = "segredo-que-nao-pode-vazar"
        app = vistoria_app.AppEmTeste(cfg, pasta)
        with app as url:
            self.assertEqual(url, "http://127.0.0.1:8765/")
            env = Path(f"/proc/{app.proc.pid}/environ").read_bytes()
            self.assertNotIn(b"segredo-que-nao-pode-vazar", env)
        self.assertIsNotNone(app.proc.poll())
        del os.environ["ANTHROPIC_API_KEY"]

    def test_desligado_por_padrao(self):
        with vistoria_app.AppEmTeste({}, tempfile.mkdtemp()) as url:
            self.assertIsNone(url)


if __name__ == "__main__":
    unittest.main()


class TestPainel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import painel
        cls.painel = painel
        cls.emp = nova_empresa()
        cls.emp.rodar()
        cls.emp.mem.log("ideias", "fala", "<script>alert(1)</script>")
        (cls.emp.base / "atas" / "999_teste.md").write_text("# Ata\n- **ok** https://exemplo.com/a?b=1\n<img src=x onerror=alert(1)>")
        cls.srv = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), painel.criar_handler(painel.Leitor(cls.emp.base, CFG), CFG, "senha-forte-1"))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, caminho, senha="senha-forte-1"):
        import base64
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.url + caminho)
        if senha:
            req.add_header("Authorization", "Basic " + base64.b64encode(f"u:{senha}".encode()).decode())
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as err:
            return err.code, ""

    def test_inicio_mostra_empresa(self):
        st, html_ = self.get("/")
        self.assertEqual(st, 200)
        for t in ("Diário de Obra", "Linha de produção", "Quadro de pessoal", "Téo", "Jonas", "Lúcia", "Rafa", "concluída"):
            self.assertIn(t, html_)
        self.assertNotIn("<script>alert", html_)
        self.assertIn("&lt;script&gt;", html_)

    def test_ata_renderiza_sem_xss(self):
        st, html_ = self.get("/ata/999_teste.md")
        self.assertEqual(st, 200)
        self.assertIn("<b>ok</b>", html_)
        self.assertIn('href="https://exemplo.com/a?b=1"', html_)
        self.assertNotIn("<img src=x", html_)

    def test_bloqueios(self):
        self.assertEqual(self.get("/", senha=None)[0], 401)
        self.assertEqual(self.get("/", senha="errada")[0], 401)
        for ruim in ("/ata/../empresa.db", "/ata/..%2Fempresa.db", "/doc/%2e%2e%2f%2e%2e%2fconfig.json", "/nada"):
            self.assertEqual(self.get(ruim)[0], 404, ruim)

    def test_md_links(self):
        self.assertIn('href="https://a.com/teste-lt"', self.painel.md("veja https://a.com/teste-lt"))


class TestRegraSemAnuncio(unittest.TestCase):
    def test_ideia_sem_canal_organico_e_descartada(self):
        e = nova_empresa()
        orig = e.a["ideias"].json

        def sem_canal(*a, **k):
            r = orig(*a, **k)
            for i in r["ideias"]:
                i["canal_organico"] = {"tipo": "anuncio_pago", "evidencia_url": "https://x"}
            return r
        e.a["ideias"].json = sem_canal
        with self.assertRaises(IdeiaReprovada):
            e.fase_ideacao()

    def test_canal_nao_validado_pelo_pesquisador_mata_a_ideia(self):
        e = nova_empresa()
        orig = e.a["pesquisador"].json

        def valida_sem_canal(tarefa, formato, *a, **k):
            r = orig(tarefa, formato, *a, **k)
            for v in r.get("validacao", []):
                v["canal_validado"] = False
            return r
        e.a["pesquisador"].json = valida_sem_canal
        with self.assertRaises(IdeiaReprovada):
            e.fase_ideacao()

    def test_objetivo_chega_aos_agentes(self):
        e = nova_empresa()
        self.assertIn("SEM anúncio pago", e.a["growth"].system)
        self.assertIn("SEM anúncio pago", e.a["juiz"].system)
