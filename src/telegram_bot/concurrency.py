"""Bounded per-chat serialization across all Telegram handlers."""
import asyncio


class ChatSerializationMiddleware:
    def __init__(self, stripes=128):
        if type(stripes) is not int or stripes < 1:
            raise ValueError('Invalid stripe count')
        self.locks = [asyncio.Lock() for _ in range(stripes)]

    async def __call__(self, handler, event, data):
        message = getattr(event, 'message', None)
        chat_id = getattr(getattr(message, 'chat', None), 'id', None)
        index = chat_id % len(self.locks) if type(chat_id) is int else 0
        async with self.locks[index]:
            return await handler(event, data)
