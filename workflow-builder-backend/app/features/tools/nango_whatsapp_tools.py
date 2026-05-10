"""WhatsApp Business Cloud API tools backed by Nango proxy.

Each tool wraps a WhatsApp Business Cloud API endpoint, routing the call
through the Nango proxy so that OAuth token management is handled entirely
by Nango.

API version: v21.0 (Meta Graph API).
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "whatsapp-business"
_API = "v21.0"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class SendTextMessageInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID (sender)")
    to: str = Field(..., description="Recipient phone number in international format (e.g. '14155238886')")
    body: str = Field(..., description="Text message body (max 4096 characters)")
    preview_url: bool = Field(default=False, description="Whether to show URL previews in the message")


class SendTemplateMessageInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID (sender)")
    to: str = Field(..., description="Recipient phone number in international format")
    template_name: str = Field(..., description="Name of the approved message template")
    language_code: str = Field(default="en_US", description="Template language code (e.g. 'en_US', 'es')")
    components: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description="Template components with parameters (header, body, button variables)",
    )


class SendMediaMessageInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID (sender)")
    to: str = Field(..., description="Recipient phone number in international format")
    media_type: str = Field(..., description="Media type: 'image', 'document', 'audio', or 'video'")
    media_url: Optional[str] = Field(default=None, description="Public URL of the media file")
    media_id: Optional[str] = Field(default=None, description="Media ID from a previous upload")
    caption: Optional[str] = Field(default=None, description="Caption for image/video/document (max 1024 chars)")
    filename: Optional[str] = Field(default=None, description="Filename for document media type")


class SendInteractiveMessageInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID (sender)")
    to: str = Field(..., description="Recipient phone number in international format")
    interactive_type: str = Field(..., description="Interactive type: 'button', 'list', 'product', or 'product_list'")
    header: Optional[dict[str, Any]] = Field(default=None, description="Header object (type: text/image/video/document)")
    body_text: str = Field(..., description="Body text of the interactive message")
    footer_text: Optional[str] = Field(default=None, description="Footer text")
    buttons: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description="Button objects for 'button' type (max 3 reply buttons)",
    )
    sections: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description="Section objects for 'list' type (rows with id, title, description)",
    )
    button_text: Optional[str] = Field(
        default=None,
        description="Button text for 'list' type (the CTA that opens the list)",
    )


class MarkAsReadInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID")
    message_id: str = Field(..., description="ID of the message to mark as read")


class GetBusinessProfileInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID")


class UpdateBusinessProfileInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID")
    about: Optional[str] = Field(default=None, description="About text (max 139 characters)")
    address: Optional[str] = Field(default=None, description="Business address (max 256 characters)")
    description: Optional[str] = Field(default=None, description="Business description (max 512 characters)")
    email: Optional[str] = Field(default=None, description="Business email address")
    vertical: Optional[str] = Field(default=None, description="Industry vertical (e.g. 'RETAIL', 'TECH')")
    websites: Optional[list[str]] = Field(default=None, description="Business websites (max 2)")


class GetPhoneNumberInfoInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID")


class ListMessageTemplatesInput(BaseModel):
    waba_id: str = Field(..., description="WhatsApp Business Account ID")
    limit: int = Field(default=20, description="Max templates to return")
    status: Optional[str] = Field(default=None, description="Filter by status: APPROVED, PENDING, REJECTED")


class UploadMediaInput(BaseModel):
    phone_number_id: str = Field(..., description="WhatsApp Business phone number ID")
    media_url: str = Field(..., description="Public URL of the media file to upload")
    media_type: str = Field(
        default="image/jpeg",
        description="MIME type (e.g. 'image/jpeg', 'image/png', 'application/pdf', 'video/mp4')",
    )


class GetMediaUrlInput(BaseModel):
    media_id: str = Field(..., description="Media ID to retrieve the download URL for")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_send_text_message(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        to: str = "",
        body: str = "",
        preview_url: bool = False,
    ) -> str:
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": preview_url, "body": body},
        }
        result = await client.post(f"{_API}/{phone_number_id}/messages", json_body=payload)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_send_text_message",
        description="Send a text message to a WhatsApp number.",
        args_schema=SendTextMessageInput,
    )


def _make_send_template_message(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        to: str = "",
        template_name: str = "",
        language_code: str = "en_US",
        components: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        template: dict[str, Any] = {
            "name": template_name,
            "language": {"code": language_code},
        }
        if components:
            template["components"] = components

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "template",
            "template": template,
        }
        result = await client.post(f"{_API}/{phone_number_id}/messages", json_body=payload)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_send_template_message",
        description=(
            "Send a pre-approved template message. Required for initiating "
            "conversations outside the 24-hour customer service window."
        ),
        args_schema=SendTemplateMessageInput,
    )


def _make_send_media_message(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        to: str = "",
        media_type: str = "",
        media_url: Optional[str] = None,
        media_id: Optional[str] = None,
        caption: Optional[str] = None,
        filename: Optional[str] = None,
    ) -> str:
        if not media_url and not media_id:
            return json.dumps({"error": "Provide either media_url or media_id"})

        media_obj: dict[str, Any] = {}
        if media_id:
            media_obj["id"] = media_id
        elif media_url:
            media_obj["link"] = media_url
        if caption and media_type in ("image", "video", "document"):
            media_obj["caption"] = caption
        if filename and media_type == "document":
            media_obj["filename"] = filename

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": media_type,
            media_type: media_obj,
        }
        result = await client.post(f"{_API}/{phone_number_id}/messages", json_body=payload)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_send_media_message",
        description="Send an image, document, audio, or video message via WhatsApp.",
        args_schema=SendMediaMessageInput,
    )


def _make_send_interactive_message(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        to: str = "",
        interactive_type: str = "",
        header: Optional[dict[str, Any]] = None,
        body_text: str = "",
        footer_text: Optional[str] = None,
        buttons: Optional[list[dict[str, Any]]] = None,
        sections: Optional[list[dict[str, Any]]] = None,
        button_text: Optional[str] = None,
    ) -> str:
        interactive: dict[str, Any] = {
            "type": interactive_type,
            "body": {"text": body_text},
        }
        if header:
            interactive["header"] = header
        if footer_text:
            interactive["footer"] = {"text": footer_text}

        if interactive_type == "button" and buttons:
            interactive["action"] = {"buttons": buttons}
        elif interactive_type == "list" and sections:
            action: dict[str, Any] = {"sections": sections}
            if button_text:
                action["button"] = button_text
            interactive["action"] = action

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
        result = await client.post(f"{_API}/{phone_number_id}/messages", json_body=payload)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_send_interactive_message",
        description=(
            "Send an interactive message with reply buttons or a list menu. "
            "Use 'button' type for up to 3 quick-reply buttons, "
            "'list' type for a scrollable list of options."
        ),
        args_schema=SendInteractiveMessageInput,
    )


def _make_mark_as_read(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        message_id: str = "",
    ) -> str:
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        result = await client.post(f"{_API}/{phone_number_id}/messages", json_body=payload)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_mark_as_read",
        description="Mark an incoming WhatsApp message as read (sends blue checkmarks).",
        args_schema=MarkAsReadInput,
    )


def _make_get_business_profile(client: NangoProxyClient) -> StructuredTool:

    async def _run(phone_number_id: str = "") -> str:
        params = {"fields": "about,address,description,email,profile_picture_url,websites,vertical"}
        result = await client.get(
            f"{_API}/{phone_number_id}/whatsapp_business_profile",
            params=params,
        )
        data = result.get("data", [result])
        profile = data[0] if data else {}
        return json.dumps(profile, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_get_business_profile",
        description="Get the WhatsApp Business profile (about, address, description, websites).",
        args_schema=GetBusinessProfileInput,
    )


def _make_update_business_profile(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        about: Optional[str] = None,
        address: Optional[str] = None,
        description: Optional[str] = None,
        email: Optional[str] = None,
        vertical: Optional[str] = None,
        websites: Optional[list[str]] = None,
    ) -> str:
        payload: dict[str, Any] = {"messaging_product": "whatsapp"}
        if about is not None:
            payload["about"] = about
        if address is not None:
            payload["address"] = address
        if description is not None:
            payload["description"] = description
        if email is not None:
            payload["email"] = email
        if vertical is not None:
            payload["vertical"] = vertical
        if websites is not None:
            payload["websites"] = websites

        if len(payload) <= 1:
            return json.dumps({"error": "No fields provided to update"})

        result = await client.post(
            f"{_API}/{phone_number_id}/whatsapp_business_profile",
            json_body=payload,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_update_business_profile",
        description="Update the WhatsApp Business profile (about, address, description, email, websites).",
        args_schema=UpdateBusinessProfileInput,
    )


def _make_get_phone_number_info(client: NangoProxyClient) -> StructuredTool:

    async def _run(phone_number_id: str = "") -> str:
        params = {
            "fields": "verified_name,code_verification_status,display_phone_number,quality_rating,platform_type,throughput,id,name_status",
        }
        result = await client.get(f"{_API}/{phone_number_id}", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_get_phone_number_info",
        description="Get information about a registered WhatsApp Business phone number.",
        args_schema=GetPhoneNumberInfoInput,
    )


def _make_list_message_templates(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        waba_id: str = "",
        limit: int = 20,
        status: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "fields": "name,language,status,category,components",
            "limit": limit,
        }
        if status:
            params["status"] = status
        result = await client.get(f"{_API}/{waba_id}/message_templates", params=params)
        templates = result.get("data", [])
        return json.dumps({
            "templates": templates,
            "total": len(templates),
            "paging": result.get("paging"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_list_message_templates",
        description="List message templates for the WhatsApp Business Account. Use to discover available template names before sending template messages.",
        args_schema=ListMessageTemplatesInput,
    )


def _make_upload_media(client: NangoProxyClient) -> StructuredTool:

    async def _run(
        phone_number_id: str = "",
        media_url: str = "",
        media_type: str = "image/jpeg",
    ) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=60.0) as http:
            resp = await http.get(media_url)
            resp.raise_for_status()
            file_bytes = resp.content

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "type": media_type,
        }
        result = await client.post(
            f"{_API}/{phone_number_id}/media",
            json_body={**payload, "file_size": len(file_bytes)},
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_upload_media",
        description="Upload media for later use in messages. Returns a media ID.",
        args_schema=UploadMediaInput,
    )


def _make_get_media_url(client: NangoProxyClient) -> StructuredTool:

    async def _run(media_id: str = "") -> str:
        result = await client.get(f"{_API}/{media_id}")
        return json.dumps({
            "id": result.get("id"),
            "url": result.get("url"),
            "mime_type": result.get("mime_type"),
            "sha256": result.get("sha256"),
            "file_size": result.get("file_size"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_whatsapp_get_media_url",
        description="Get the download URL for a media file by its ID.",
        args_schema=GetMediaUrlInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_whatsapp_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed WhatsApp Business Cloud API tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_send_text_message(client),
        _make_send_template_message(client),
        _make_send_media_message(client),
        _make_send_interactive_message(client),
        _make_mark_as_read(client),
        _make_get_business_profile(client),
        _make_update_business_profile(client),
        _make_get_phone_number_info(client),
        _make_list_message_templates(client),
        _make_upload_media(client),
        _make_get_media_url(client),
    ]
