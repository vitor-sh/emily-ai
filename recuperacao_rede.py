"""Prazo compartilhado e leitura cancelável de streams de modelo."""
from __future__ import annotations

import queue
import threading
import time


class Cancelado(Exception):
    """O consumidor cancelou a leitura; não é falha para tentar de novo."""


class RecuperacaoRede:
    """Um episódio único, compartilhado por chamada, reaberturas e fallbacks."""

    def __init__(self, segundos: float = 300.0, cancelamento=None, clock=time.monotonic,
                 max_tentativas: int = 18):
        self.clock = clock
        self.comeco = clock()
        self.segundos = max(0.001, float(segundos))
        self.cancelamento = cancelamento or threading.Event()
        self.max_tentativas = max(1, int(max_tentativas))
        self.tentativas = 0

    def pode_tentar(self) -> bool:
        return not self.expirou() and self.tentativas < self.max_tentativas

    def reservar_tentativa(self) -> bool:
        if not self.pode_tentar():
            return False
        self.tentativas += 1
        return True

    def renovar(self) -> None:
        """Chegou dado do modelo: a conexão está viva e o prazo recomeça.

        O prazo mede quanto tempo a Emily fica SEM resposta tentando reconectar.
        Uma geração longa e saudável (respostas de 5 min com contexto grande)
        não pode gastar esse prazo; antes, aos 300 s, o stream era cortado no
        meio com "stream ficou 1s sem entregar dados" e a tarefa parava.
        As tentativas já gastas continuam contando."""
        self.comeco = self.clock()

    def restante(self) -> float:
        return max(0.0, self.segundos - (self.clock() - self.comeco))

    def expirou(self) -> bool:
        return self.cancelamento.is_set() or self.restante() <= 0

    def espera(self, segundos: float) -> bool:
        """Espera interruptível. False = cancelou ou esgotou o episódio."""
        if self.expirou():
            return False
        self.cancelamento.wait(min(max(0.0, float(segundos)), self.restante()))
        return not self.expirou()


class IteradorCancelavel:
    """Entrega itens por uma fila enquanto o worker lê o stream real.

    O worker é daemon e nunca recebe join no caminho de cancelamento/timeout.
    Fechar a resposta original é o que deve acordar um next() bloqueado. Um
    pequeno limite na fila impede que o produtor leia a resposta inteira antes
    do consumidor.
    """

    def __init__(self, iteravel, cancelamento=None, timeout: float = 60.0):
        self._iteravel = iter(iteravel)
        self._cancelamento = cancelamento or threading.Event()
        self._timeout = max(0.001, float(timeout))
        self._fila = queue.Queue(maxsize=1)
        self._pedidos = queue.Queue(maxsize=1)
        self._fechado = threading.Event()
        self._thread = None

    def _iniciar(self) -> None:
        if self._thread is None and not self._fechado.is_set():
            self._thread = threading.Thread(
                target=self._produzir, name="emily-stream-leitura", daemon=True)
            self._thread.start()

    def _publicar(self, evento) -> None:
        while not self._fechado.is_set():
            try:
                self._fila.put(evento, timeout=0.1)
                return
            except queue.Full:
                pass

    def _produzir(self) -> None:
        while not self._fechado.is_set():
            try:
                self._pedidos.get(timeout=0.1)
            except queue.Empty:
                continue
            if self._fechado.is_set():
                return
            try:
                item = next(self._iteravel)
                self._publicar(("item", item))
            except StopIteration:
                self._publicar(("stop", None))
                return
            except BaseException as erro:  # repassa o tipo original ao consumidor
                self._publicar(("erro", erro))
                return

    def configurar(self, cancelamento=None, timeout: float | None = None) -> None:
        if cancelamento is not None:
            self._cancelamento = cancelamento
        if timeout is not None:
            self._timeout = max(0.001, float(timeout))

    def fechar(self) -> None:
        if self._fechado.is_set():
            return
        self._fechado.set()
        try:
            self._pedidos.put_nowait(None)
        except queue.Full:
            pass
        try:
            self._iteravel.close()
        except (AttributeError, OSError, RuntimeError):
            pass
        except Exception:
            pass

    def proximo(self, timeout: float | None = None):
        if self._fechado.is_set() or self._cancelamento.is_set():
            self.fechar()
            raise Cancelado()
        self._iniciar()
        self._pedidos.put(None)
        limite = self._timeout if timeout is None else max(0.001, float(timeout))
        prazo = time.monotonic() + limite
        while True:
            if self._fechado.is_set() or self._cancelamento.is_set():
                self.fechar()
                raise Cancelado()
            try:
                tipo, valor = self._fila.get(timeout=min(0.1, max(0.001, prazo - time.monotonic())))
            except queue.Empty:
                if time.monotonic() >= prazo:
                    self.fechar()
                    raise TimeoutError(f"stream ficou {limite:.0f}s sem entregar dados")
                continue
            if tipo == "item":
                return valor
            self.fechar()
            if tipo == "stop":
                raise StopIteration
            raise valor

    def __iter__(self):
        return self

    def __next__(self):
        return self.proximo()
