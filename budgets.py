"""FIFO admission for model requests and conservative, user-configurable task budgets."""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager

from storage import compact


class BudgetExceeded(Exception):
    pass


class Dispatcher:
    """Release the model slot during tools and human review. Distinct providers have separate queues."""

    def __init__(self):
        self.cv = threading.Condition()
        self.queues = defaultdict(deque)
        self.busy = defaultdict(int)

    @contextmanager
    def acquire(self, job):
        group = "local" if job.cfg["provider"] == "local" else "remote"
        capacity = 1 if group == "local" else 4
        ticket = object()
        with self.cv:
            queue = self.queues[group]
            queue.append(ticket)
            waiting = False
            try:
                while self.busy[group] >= capacity or queue[0] is not ticket:
                    job.check()
                    if not waiting:
                        job.publish(state="queued", status="等待前面的模型请求")
                        waiting = True
                    self.cv.wait(0.2)
                job.check()
            finally:
                queue.remove(ticket)
                self.cv.notify_all()
            self.busy[group] += 1
        try:
            if waiting:
                job.publish(state="running", status="开始模型请求")
            yield
        finally:
            with self.cv:
                self.busy[group] -= 1
                self.cv.notify_all()


class Budget:
    def __init__(self, cfg):
        self.cfg = cfg
        self.start = time.monotonic()
        self.paused = 0
        self.pause_start = None
        self.input = self.output = 0
        self.estimated = False
        self.timed_out = False

    def pause(self):
        self.pause_start = time.monotonic()

    def resume(self):
        if self.pause_start is not None:
            self.paused += time.monotonic() - self.pause_start
            self.pause_start = None

    def elapsed(self):
        return (self.pause_start or time.monotonic()) - self.start - self.paused

    def cost(self):
        if self.cfg["provider"] == "local":
            return 0
        if not (self.cfg["input_price"] and self.cfg["output_price"]):
            return None
        return (
            self.input * self.cfg["input_price"] + self.output * self.cfg["output_price"]
        ) / 1_000_000

    def summary(self):
        return {
            "seconds": round(self.elapsed(), 2),
            "max_seconds": self.cfg["max_seconds"],
            "tokens": self.input + self.output,
            "max_tokens": self.cfg["max_tokens"],
            "estimated": self.estimated,
            "cost_fen": self.cost(),
            "max_cost_fen": self.cfg["max_cost_fen"] if self.cfg["provider"] != "local" else 0,
        }

    def timeout(self):
        return self.timed_out or bool(
            self.cfg["max_seconds"] and self.elapsed() >= self.cfg["max_seconds"]
        )

    def check_time(self):
        if self.timeout():
            raise BudgetExceeded("已到执行时长上限，等待审批的时间未计入。")

    @contextmanager
    def request(self, client, messages, tools):
        self.check_time()
        cfg = self.cfg
        # Exact provider tokenization is unknown before a request. Use a conservative byte estimate.
        bound = len(compact([messages, tools]).encode("utf8")) + 32
        cap = 0
        if cfg["max_tokens"]:
            cap = cfg["max_tokens"] - self.input - self.output - bound
            if cap < 1:
                raise BudgetExceeded("按本轮输入估算，剩余 token 预算不足。已停止发起新请求。")
        if cfg["provider"] != "local" and cfg["max_cost_fen"]:
            remaining = (cfg["max_cost_fen"] - self.cost()) * 1_000_000 - bound * cfg["input_price"]
            limit = math.floor(remaining / cfg["output_price"])
            if limit < 1:
                raise BudgetExceeded("按设置的单价估计，剩余费用预算不足。已停止发起新请求。")
            cap = min(cap, limit) if cap else limit
        timer = None

        def expire():
            self.timed_out = True
            client.interrupt()

        if cfg["max_seconds"]:
            timer = threading.Timer(max(0, cfg["max_seconds"] - self.elapsed()), expire)
            timer.daemon = True
            timer.start()
        try:
            yield {**cfg, "_output_cap": cap} if cap else cfg
        finally:
            if timer:
                timer.cancel()
            self.check_time()

    def record(self, messages, tools, result, usage):
        incoming = usage.get("prompt_tokens")
        outgoing = usage.get("completion_tokens")
        if not incoming or not outgoing:
            self.estimated = True
        self.input += incoming or len(compact([messages, tools]).encode("utf8"))
        self.output += outgoing or len(compact(result).encode("utf8"))
