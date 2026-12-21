"""Sobe o SaaS construído só durante a vistoria, para as sondas testarem de verdade.

DESLIGADO por padrão: rodar código gerado por IA na sua Pi é um risco. Quando ligado:
- roda sem a ANTHROPIC_API_KEY no ambiente;
- com limite de memória (1 GB) e de CPU;
- é encerrado ao fim de cada rodada de vistoria.
Alternativa mais segura: suba o app você mesmo e informe "url_existente" no config.json.
"""
import os
import shlex
import signal
import subprocess
import tempfile
import time
import urllib.request


def _limites():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (600, 600))


class AppEmTeste:
    def __init__(self, cfg, pasta):
        self.cfg, self.pasta, self.proc = cfg or {}, pasta, None

    def __enter__(self):
        if self.cfg.get("url_existente"):
            return self.cfg["url_existente"]
        if not self.cfg.get("executar_app") or not self.cfg.get("comando"):
            return None
        url = self.cfg.get("url", "http://127.0.0.1:8080")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tempfile.mkdtemp(prefix="vistoria-"),
               "LANG": "C.UTF-8", **{k: str(v) for k, v in self.cfg.get("env", {}).items()}}
        self.proc = subprocess.Popen(shlex.split(self.cfg["comando"]), cwd=self.pasta, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True, preexec_fn=_limites)
        for _ in range(40):
            time.sleep(0.5)
            if self.proc.poll() is not None:
                return None  # app quebrou ao iniciar (vira achado da vistoria)
            try:
                urllib.request.urlopen(url, timeout=2)
                return url
            except urllib.error.HTTPError:
                return url
            except Exception:
                continue
        return None

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(5)
            except Exception:
                os.killpg(self.proc.pid, signal.SIGKILL)
        return False
