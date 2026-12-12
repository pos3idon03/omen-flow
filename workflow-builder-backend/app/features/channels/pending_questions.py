"""Does this sender have an open question on this channel?"""

from app.dal import pending_interrupt_dal, pending_route_selection_dal


async def has_pending_question(channel_id: str, sender_key: str) -> bool:
    """True when this exact sender key, on this channel row, awaits an answer.

    Both lookups filter on the channel row id and the full sender key, so two
    bots, two threads and two people never share a question.
    """
    if await pending_route_selection_dal.get_active_for_sender(channel_id, sender_key):
        return True
    return bool(await pending_interrupt_dal.get_pending_for_sender(channel_id, sender_key))
