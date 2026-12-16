"""Bound Telegram messages by UTF-16 units, preserve every character."""
import re
from datetime import date


def split_message(text, limit=3800):
    if not isinstance(text,str) or not text or limit < 2:
        raise ValueError('Invalid message')
    chunks=[]
    start=0
    while start < len(text):
        end=start; units=0; newline=None
        while end < len(text):
            width=2 if ord(text[end])>0xffff else 1
            if units+width>limit: break
            units+=width; end+=1
            if text[end-1]=='\n': newline=end
        if end<len(text) and newline is not None and newline>start:
            end=newline
        chunks.append(text[start:end]); start=end
    return chunks


def display_report(text):
    # The renderer emits ID: as a pipe-separated column. Remove only that column.
    text=re.sub(r'[ \t]*\|[ \t]*ID:[ \t]*[^|\r\n]*?([ \t]*)(?=\||\r?$)', lambda m: ' ' if m.end() < len(text) and text[m.end()] == '|' else '', text, flags=re.MULTILINE)
    text=re.sub(r"(\b\d{2}\.\d{2}\.\d{4})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?", r"\1", text)
    def date_only(m):
        try: return date.fromisoformat(m.group(0)[:10]).strftime('%d.%m.%Y')
        except ValueError: return m.group(0)
    return re.sub(r'(?<!\d)\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?(?!\d)', lambda m: date_only(m)[:10], text)


async def send_text(message, text, markup):
    parts=split_message(display_report(text))
    for i,part in enumerate(parts):
        await message.answer(part, reply_markup=markup if i==len(parts)-1 else None, parse_mode=None)
