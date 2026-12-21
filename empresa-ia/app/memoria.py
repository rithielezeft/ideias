"""Memória persistente da empresa (SQLite). Permite retomar após queda de energia."""
import datetime
import json
import sqlite3


def agora():
    return datetime.datetime.now().isoformat(timespec="seconds")


def hoje():
    return datetime.date.today().isoformat()


class Memoria:
    def __init__(self, caminho):
        self.db = sqlite3.connect(str(caminho))
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS eventos(
                id INTEGER PRIMARY KEY, ts TEXT, fase TEXT, agente TEXT, tipo TEXT, conteudo TEXT);
            CREATE TABLE IF NOT EXISTS estado(chave TEXT PRIMARY KEY, valor TEXT);
            CREATE TABLE IF NOT EXISTS gastos(
                dia TEXT PRIMARY KEY, usd REAL, tok_in INTEGER, tok_out INTEGER, chamadas INTEGER);
            """
        )
        self.fase = "-"

    # ---------- eventos ----------
    def log(self, agente, tipo, conteudo):
        if not isinstance(conteudo, str):
            conteudo = json.dumps(conteudo, ensure_ascii=False)
        self.db.execute(
            "INSERT INTO eventos(ts, fase, agente, tipo, conteudo) VALUES (?,?,?,?,?)",
            (agora(), self.fase, agente, tipo, conteudo),
        )
        self.db.commit()

    def ultimos(self, n=15):
        cur = self.db.execute(
            "SELECT ts, fase, agente, tipo, substr(conteudo,1,160) FROM eventos ORDER BY id DESC LIMIT ?",
            (n,),
        )
        return list(reversed(cur.fetchall()))

    # ---------- estado (chave/valor JSON) ----------
    def get(self, chave, padrao=None):
        row = self.db.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
        return json.loads(row[0]) if row else padrao

    def set(self, chave, valor):
        self.db.execute(
            "INSERT INTO estado(chave, valor) VALUES (?,?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (chave, json.dumps(valor, ensure_ascii=False)),
        )
        self.db.commit()

    # ---------- gastos ----------
    def registrar_gasto(self, usd, tok_in, tok_out):
        self.db.execute(
            "INSERT INTO gastos(dia, usd, tok_in, tok_out, chamadas) VALUES (?,?,?,?,1) "
            "ON CONFLICT(dia) DO UPDATE SET usd=usd+excluded.usd, tok_in=tok_in+excluded.tok_in, "
            "tok_out=tok_out+excluded.tok_out, chamadas=chamadas+1",
            (hoje(), usd, tok_in, tok_out),
        )
        self.db.commit()

    def gasto_hoje(self):
        row = self.db.execute("SELECT usd FROM gastos WHERE dia=?", (hoje(),)).fetchone()
        return row[0] if row else 0.0

    def gasto_total(self):
        row = self.db.execute("SELECT COALESCE(SUM(usd),0) FROM gastos").fetchone()
        return row[0]
