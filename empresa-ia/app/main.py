#!/usr/bin/env python3
"""Empresa IA — 10 agentes + tribunal criando um SaaS na Raspberry Pi.

Uso:
  python3 main.py rodar      # roda até terminar ou bater o orçamento
  python3 main.py daemon     # modo noturno: se bater o limite diário, dorme até amanhã e continua
  python3 main.py status     # mostra fase, gastos e últimos eventos
  python3 main.py painel     # Diário de Obra ao vivo em http://127.0.0.1:8090 (--rede + PAINEL_SENHA p/ abrir na rede)
  python3 main.py parar      # pede parada segura (entre uma etapa e outra)
  python3 main.py continuar  # remove o pedido de parada
"""
import datetime
import json
import os
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from empresa import Empresa, IdeiaReprovada, ParadaSolicitada  # noqa: E402
from llm import OrcamentoEsgotado  # noqa: E402


def carregar():
    cfg = json.loads((AQUI / "config.json").read_text(encoding="utf-8"))
    base = Path(os.path.expanduser(os.environ.get("EMPRESA_BASE", cfg["pasta_base"])))
    return cfg, base


def segundos_ate_amanha():
    agora = datetime.datetime.now()
    amanha = datetime.datetime.combine(agora.date() + datetime.timedelta(days=1), datetime.time(0, 5))
    return (amanha - agora).total_seconds()


def cmd_rodar(cfg, base, daemon=False):
    emp = Empresa(cfg, base)
    while True:
        try:
            emp.rodar()
            print("✅ Projeto concluído. Leia RELATORIO_MATINAL.md")
            return 0
        except IdeiaReprovada as e:
            emp.mem.log("juiz", "reprovacao_geral", str(e))
            print(f"⚖️  {e}")
            return 0
        except ParadaSolicitada:
            emp.mem.log("sistema", "parada", "Parada solicitada pelos donos")
            print("⏸  Parado a pedido (arquivo PARAR). Use 'continuar' para retomar.")
            return 0
        except OrcamentoEsgotado as e:
            emp.mem.log("sistema", "orcamento", str(e))
            if e.tipo == "total" or not daemon:
                print(f"💸 {e}. Progresso salvo; aumente o limite no config.json para continuar.")
                return 0
            s = segundos_ate_amanha()
            print(f"💤 Limite diário atingido. Dormindo {s/3600:.1f}h até amanhã.")
            time.sleep(s)


def cmd_status(cfg, base):
    from memoria import Memoria
    if not (base / "empresa.db").exists():
        print("Empresa ainda não começou.")
        return 0
    mem = Memoria(base / "empresa.db")
    o = cfg["orcamento"]
    print(f"Fase atual: {mem.get('fase_atual', '-')}")
    print(f"Gasto hoje: US$ {mem.gasto_hoje():.3f} / {o['usd_por_dia']}   total: US$ {mem.gasto_total():.3f} / {o['usd_total']}")
    print(f"Parada solicitada: {'sim' if (base / 'PARAR').exists() else 'não'}")
    print("\nÚltimos eventos:")
    for ts, fase, ag, tipo, txt in mem.ultimos(15):
        print(f"  {ts} [{fase}] {ag}/{tipo}: {txt.replace(chr(10), ' ')}")
    return 0


def main():
    cfg, base = carregar()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "rodar":
        return cmd_rodar(cfg, base)
    if cmd == "daemon":
        return cmd_rodar(cfg, base, daemon=True)
    if cmd == "status":
        return cmd_status(cfg, base)
    if cmd == "painel":
        from painel import servir
        servir(cfg, base, rede="--rede" in sys.argv,
               porta=int(os.environ.get("PAINEL_PORTA", "8090")))
        return 0
    if cmd == "parar":
        base.mkdir(parents=True, exist_ok=True)
        (base / "PARAR").touch()
        print("Pedido de parada registrado.")
        return 0
    if cmd == "continuar":
        (base / "PARAR").unlink(missing_ok=True)
        print("Pedido de parada removido.")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
