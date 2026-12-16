"""Bounded process-local replay protection for Telegram updates."""
import asyncio
import logging
import time
from collections import OrderedDict
from aiogram import BaseMiddleware
from src.telegram_bot.handlers import updates

logger = logging.getLogger(__name__)

class UpdateDeduplicationMiddleware(BaseMiddleware):
    def __init__(self, *, capacity=4096, ttl=3600):
        self.capacity = capacity
        self.ttl = ttl
        self.completed = OrderedDict()
        self.inflight = set()
        self.lock = asyncio.Lock()

    async def __call__(self, handler, event, data):
        key = (getattr(data.get('bot'), 'id', None), event.update_id)
        async with self.lock:
            now = time.monotonic()
            while self.completed and now - next(iter(self.completed.values())) >= self.ttl:
                self.completed.popitem(last=False)
            if key in self.inflight or key in self.completed:
                logger.info('Duplicate Telegram update suppressed.')
                return None
            self.inflight.add(key)
        try:
            result = await handler(event, data)
            async with self.lock:
                self.completed[key] = time.monotonic()
                while len(self.completed) > self.capacity:
                    self.completed.popitem(last=False)
            return result
        finally:
            async with self.lock:
                self.inflight.discard(key)

class ReleaseNoticeMiddleware(BaseMiddleware):
    def __init__(self, resume):
        self.resume = resume

    async def __call__(self, handler, event, data):
        if event.message is not None and await updates.gate(event.message, self.resume):
            return None
        return await handler(event, data)
