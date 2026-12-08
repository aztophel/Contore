from __future__ import annotations

from io import BytesIO

from discord import Attachment, Client, File

from config import STORAGE_CHANNEL_ID


async def persist_attachment(client: Client, attachment: Attachment) -> str:
    data = await attachment.read()
    channel = client.get_channel(STORAGE_CHANNEL_ID) or await client.fetch_channel(STORAGE_CHANNEL_ID)
    msg = await channel.send(file=File(BytesIO(data), filename=attachment.filename))
    return msg.attachments[0].url
