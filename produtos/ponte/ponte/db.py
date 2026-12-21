"""Banco SQLite do Ponte: lojas, fila de trabalho com reenvio, mapeamentos e diário legível."""
import datetime as dt
import json
import sqlite3
import threading

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS lojas(
  shop TEXT PRIMARY KEY,
  shopify_token TEXT,
  escopos TEXT,
  instalada_em TEXT,
  desinstalada_em TEXT,
  bling_access TEXT, bling_refresh TEXT, bling_expira TEXT,
  assinatura_status TEXT DEFAULT 'nenhuma',
  assinatura_conferida_em TEXT,
  margem_estoque INTEGER DEFAULT 1,
  sincronizar_estoque INTEGER DEFAULT 1,
  enviar_pedido_quando TEXT DEFAULT 'pago'
);
CREATE TABLE IF NOT EXISTS estados_oauth(
  estado TEXT PRIMARY KEY, shop TEXT NOT NULL, tipo TEXT NOT NULL, criado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS webhooks_vistos(id TEXT PRIMARY KEY, em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fila(
  id INTEGER PRIMARY KEY,
  shop TEXT NOT NULL,
  tipo TEXT NOT NULL,
  chave TEXT NOT NULL,
  dados TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pendente',
  tentativas INTEGER NOT NULL DEFAULT 0,
  proxima_em TEXT NOT NULL,
  ultimo_erro TEXT,
  criado_em TEXT NOT NULL,
  UNIQUE(shop, tipo, chave)
);
CREATE INDEX IF NOT EXISTS ix_fila ON fila(status, proxima_em);
CREATE TABLE IF NOT EXISTS pedidos(
  shop TEXT NOT NULL,
  shopify_id TEXT NOT NULL,
  shopify_nome TEXT,
  bling_id TEXT,
  nfe_numero TEXT, nfe_chave TEXT, nfe_link TEXT,
  rastreio TEXT, rastreio_enviado INTEGER DEFAULT 0, nfe_enviada INTEGER DEFAULT 0,
  cancelado INTEGER DEFAULT 0,
  atualizado_em TEXT,
  PRIMARY KEY(shop, shopify_id)
);
CREATE TABLE IF NOT EXISTS diario(
  id INTEGER PRIMARY KEY, shop TEXT NOT NULL, em TEXT NOT NULL,
  nivel TEXT NOT NULL, texto TEXT NOT NULL, referencia TEXT);
CREATE INDEX IF NOT EXISTS ix_diario ON diario(shop, id);
"""


def agora():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def daqui(segundos):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=segundos)).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, caminho):
        self.caminho = str(caminho)
        self._local = threading.local()
        self.conn().executescript(SCHEMA)

    def conn(self):
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.caminho, timeout=20)
            c.row_factory = sqlite3.Row
            self._local.c = c
        return c

    def fechar(self):
        c = getattr(self._local, "c", None)
        if c is not None:
            c.close()
            self._local.c = None

    def one(self, sql, a=()):
        return self.conn().execute(sql, a).fetchone()

    def all(self, sql, a=()):
        return self.conn().execute(sql, a).fetchall()

    def run(self, sql, a=()):
        c = self.conn()
        cur = c.execute(sql, a)
        c.commit()
        return cur

    # ---------- diário (o que o lojista lê na tela)
    def registrar(self, shop, nivel, texto, referencia=None):
        self.run("INSERT INTO diario(shop, em, nivel, texto, referencia) VALUES (?,?,?,?,?)",
                 (shop, agora(), nivel, texto[:500], referencia))

    # ---------- fila
    def enfileirar(self, shop, tipo, chave, dados, atraso=0):
        """Idempotente: o mesmo (loja, tipo, chave) não entra duas vezes enquanto pendente."""
        self.run("""INSERT INTO fila(shop, tipo, chave, dados, proxima_em, criado_em) VALUES (?,?,?,?,?,?)
                    ON CONFLICT(shop, tipo, chave) DO UPDATE SET
                      dados=excluded.dados,
                      status=CASE WHEN fila.status='feito' THEN fila.status ELSE 'pendente' END""",
                 (shop, tipo, str(chave), json.dumps(dados), daqui(atraso), agora()))

    def proximos(self, limite=20):
        return self.all("""SELECT * FROM fila WHERE status='pendente' AND proxima_em<=? ORDER BY id LIMIT ?""",
                        (agora(), limite))

    def concluir(self, job_id):
        self.run("UPDATE fila SET status='feito', ultimo_erro=NULL WHERE id=?", (job_id,))

    def falhar(self, job_id, erro, max_tentativas):
        j = self.one("SELECT tentativas FROM fila WHERE id=?", (job_id,))
        t = (j["tentativas"] if j else 0) + 1
        if t >= max_tentativas:
            self.run("UPDATE fila SET status='erro', tentativas=?, ultimo_erro=? WHERE id=?", (t, erro[:500], job_id))
            return False
        espera = min(60 * 2 ** (t - 1), 6 * 3600)  # 1 min, 2, 4, 8 ... até 6 h
        self.run("UPDATE fila SET tentativas=?, ultimo_erro=?, proxima_em=? WHERE id=?",
                 (t, erro[:500], daqui(espera), job_id))
        return True

    def reabrir(self, shop, job_id):
        return self.run("UPDATE fila SET status='pendente', tentativas=0, proxima_em=? WHERE id=? AND shop=? "
                        "AND status='erro'", (agora(), job_id, shop)).rowcount
